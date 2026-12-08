import os
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe

from fastapi import HTTPException
from google.auth import exceptions as google_errors
from google.auth.transport.requests import Request
from google.oauth2 import id_token
from itsdangerous import BadData, URLSafeTimedSerializer
from requests import Session as RequestsSession

from .authentication import CurrentBuyer, unauthorized
from .schemas import GooglePurpose

CHALLENGE_COOKIE = "emarket_google_challenge"
CHALLENGE_PATH = "/api/v1"
CHALLENGE_SECONDS = 300
GoogleVerifier = Callable[[str], dict[str, object]]


@dataclass(frozen=True)
class GoogleChallenge:
    nonce: str
    cookie: str


def _google_client_id() -> str:
    client_id = os.environ.get("EMARKET_GOOGLE_CLIENT_ID", "").strip()
    if not client_id:
        raise google_unavailable()
    return client_id


def google_unavailable() -> HTTPException:
    return HTTPException(503, "Google sign-in is temporarily unavailable. Try again.",
                         headers={"Retry-After": "5"})


def _serializer() -> URLSafeTimedSerializer:
    _google_client_id()
    secret = os.environ.get("EMARKET_GOOGLE_CHALLENGE_SECRET", "")
    if len(secret.encode()) < 32 or secret == os.environ.get("EMARKET_JWT_SIGNING_KEY"):
        raise google_unavailable()
    return URLSafeTimedSerializer(secret, salt="emarket-google-challenge", signer_kwargs={"digest_method": sha256})


def create_google_challenge(purpose: GooglePurpose, buyer: CurrentBuyer | None) -> GoogleChallenge:
    nonce = token_urlsafe(32)
    return GoogleChallenge(nonce, _serializer().dumps(
        {"nonce": nonce, "purpose": purpose, "sid": buyer.session_id if buyer else None}
    ))


def _challenge_nonce(cookie: str | None, purpose: GooglePurpose, buyer: CurrentBuyer | None) -> str:
    if not cookie or len(cookie) > 1024:
        raise unauthorized("Start Google sign-in again")
    try:
        challenge = _serializer().loads(cookie, max_age=CHALLENGE_SECONDS)
    except BadData:
        raise unauthorized("Start Google sign-in again") from None
    if (not isinstance(challenge, dict) or not isinstance(challenge.get("nonce"), str)
            or challenge.get("purpose") != purpose
            or challenge.get("sid") != (buyer.session_id if buyer else None)):
        raise unauthorized("Start Google sign-in again")
    return challenge["nonce"]


class _TimedGoogleRequest(Request):
    def __call__(self, *args, **kwargs):
        kwargs["timeout"] = 5
        return super().__call__(*args, **kwargs)


def verify_google_credential(credential: str) -> dict[str, object]:
    try:
        with RequestsSession() as session:
            return id_token.verify_oauth2_token(
                credential, _TimedGoogleRequest(session=session), audience=_google_client_id(),
            )
    except google_errors.TransportError:
        raise google_unavailable() from None
    except (ValueError, TypeError, google_errors.GoogleAuthError):
        raise unauthorized("Google could not verify this sign-in") from None


def get_google_verifier() -> GoogleVerifier:
    return verify_google_credential


def verified_google_subject(
    credential: str, cookie: str | None, purpose: GooglePurpose,
    buyer: CurrentBuyer | None, verifier: GoogleVerifier,
) -> str:
    expected_nonce = _challenge_nonce(cookie, purpose, buyer)
    if not credential:
        raise unauthorized("Google could not verify this sign-in")
    claims = verifier(credential)
    subject, email, nonce = claims.get("sub"), claims.get("email"), claims.get("nonce")
    if (not isinstance(subject, str) or not 1 <= len(subject) <= 255 or "\x00" in subject
            or not isinstance(email, str) or not email.strip() or claims.get("email_verified") is not True
            or not isinstance(nonce, str) or not compare_digest(nonce.encode(), expected_nonce.encode())):
        raise unauthorized("Google could not verify this sign-in")
    return subject
