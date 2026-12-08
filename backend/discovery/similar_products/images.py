import http.client
import ipaddress
import socket
import ssl
from concurrent.futures import Future
from contextlib import closing
from io import BytesIO
from threading import Thread, Timer
from time import monotonic
from urllib.parse import urlsplit

from PIL import Image, UnidentifiedImageError

MEDIA_HOST = "m.media-amazon.com"
DOWNLOAD_TIMEOUT = 10
MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 20_000_000
MAX_ASPECT_RATIO = 20
IMAGE_FORMATS = ("JPEG", "PNG", "WEBP")


class UnusableImage(ValueError):
    pass


class ImageDownloadError(OSError):
    pass


def image_path(url: str) -> str:
    try:
        parsed = urlsplit(url)
        allowed = (
            parsed.scheme == "https" and parsed.hostname == MEDIA_HOST
            and parsed.port in (None, 443) and parsed.username is None and parsed.password is None
        )
    except ValueError:
        allowed = False
    if not allowed or not parsed.path.startswith("/") or any(ord(char) <= 32 or ord(char) == 127 for char in url):
        raise UnusableImage("unapproved_image_url")
    return parsed.path + ("?" + parsed.query if parsed.query else "")


def public_addresses() -> list[str]:
    addresses = []
    for record in socket.getaddrinfo(MEDIA_HOST, 443, type=socket.SOCK_STREAM):
        value = ipaddress.ip_address(record[4][0])
        if not value.is_global or value.is_multicast:
            raise UnusableImage("non_public_image_address")
        addresses.append(str(value))
    if not addresses:
        raise ImageDownloadError("image_host_unavailable")
    return list(dict.fromkeys(addresses))


def remaining(deadline: float) -> float:
    timeout = deadline - monotonic()
    if timeout <= 0:
        raise TimeoutError
    return timeout


class ImageConnection(http.client.HTTPSConnection):
    def __init__(self, address: str, deadline: float, context: ssl.SSLContext):
        super().__init__(MEDIA_HOST, port=443, context=context)
        self.address = address
        self.deadline = deadline
        self.context = context

    def connect(self) -> None:
        # Use the validated address for the connection and the catalog hostname for TLS.
        connection = socket.create_connection((self.address, 443), timeout=remaining(self.deadline))
        try:
            connection.settimeout(remaining(self.deadline))
            self.sock = self.context.wrap_socket(connection, server_hostname=MEDIA_HOST)
        except BaseException:
            connection.close()
            raise


def stop_download(connection: socket.socket) -> None:
    try:
        connection.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class ImageFetcher:
    def __init__(self) -> None:
        self.context = ssl.create_default_context()
        self.lookup: Future[list[str]] | None = None

    @staticmethod
    def resolve(result: Future[list[str]]) -> None:
        try:
            result.set_result(public_addresses())
        except Exception as exc:
            result.set_exception(exc)

    def fetch(self, url: str) -> bytes:
        path = image_path(url)
        deadline = monotonic() + DOWNLOAD_TIMEOUT
        try:
            if self.lookup is None or self.lookup.done():
                self.lookup = Future()
                Thread(target=self.resolve, args=(self.lookup,), daemon=True).start()
            addresses = self.lookup.result(timeout=remaining(deadline))
            for address in addresses:
                connection = ImageConnection(address, deadline, self.context)
                try:
                    connection.connect()
                except OSError:
                    connection.close()
                    continue
                with closing(connection):
                    timer = Timer(remaining(deadline), stop_download, (connection.sock,))
                    timer.daemon = True
                    timer.start()
                    try:
                        connection.request("GET", path, headers={"Accept": "image/jpeg, image/png, image/webp"})
                        with connection.getresponse() as response:
                            return read_image_response(response, deadline)
                    finally:
                        timer.cancel()
            raise ImageDownloadError("image_host_unavailable")
        except (http.client.HTTPException, OSError, UnicodeError) as exc:
            raise ImageDownloadError("image_download_failed") from exc


def read_image_response(response: http.client.HTTPResponse, deadline: float) -> bytes:
    if response.status in {408, 425, 429} or response.status >= 500:
        raise ImageDownloadError("image_host_temporary_failure")
    if response.status != 200:
        raise UnusableImage("image_http_status")
    declared = response.getheader("Content-Length")
    if declared is not None and (not declared.isdecimal() or int(declared) > MAX_BYTES):
        raise UnusableImage("image_size_limit")
    payload = bytearray()
    while chunk := response.read(min(64 * 1024, MAX_BYTES + 1 - len(payload))):
        payload.extend(chunk)
        remaining(deadline)
        if len(payload) > MAX_BYTES:
            raise UnusableImage("image_size_limit")
    remaining(deadline)
    return bytes(payload)


def decode_image(payload: bytes) -> Image.Image:
    if len(payload) > MAX_BYTES:
        raise UnusableImage("image_size_limit")
    try:
        with Image.open(BytesIO(payload), formats=IMAGE_FORMATS) as image:
            if (image.width * image.height > MAX_PIXELS or max(image.size) > min(image.size) * MAX_ASPECT_RATIO
                    or getattr(image, "n_frames", 1) != 1):
                raise UnusableImage("image_dimensions_or_frames")
            return image.convert("RGB")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise UnusableImage("image_decode_failed") from exc
