from datetime import UTC, datetime, timedelta
from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from backend.commerce.catalog.models import ProductImage
from backend.discovery.similar_products import images
from backend.discovery.similar_products.image_embeddings import IMAGE_DIMENSIONS, IMAGE_MODEL_VERSION, preprocess_image
from backend.discovery.similar_products.image_jobs import (
    LEASE_DURATION, backfill_image_jobs, claim_image_job, finish_image_job, reconcile_product,
)
from backend.discovery.similar_products.models import ProductImageEmbedding, ProductImageEmbeddingJob

from test_buyer_checkout import checkout_db


def test_image_policy_decode_and_preprocessing(monkeypatch):
    path = images.image_path("https://m.media-amazon.com/images/a.jpg?size=320")
    assert path == "/images/a.jpg?size=320"
    for url in ("http://m.media-amazon.com/a.jpg", "https://m.media-amazon.com.example/a.jpg",
                "https://m.media-amazon.com:444/a.jpg", "https://user@m.media-amazon.com/a.jpg"):
        with pytest.raises(images.UnusableImage):
            images.image_path(url)
    monkeypatch.setattr(images.socket, "getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", ("127.0.0.1", 443))])
    with pytest.raises(images.UnusableImage, match="non_public"):
        images.public_addresses()
    payload = BytesIO()
    Image.new("RGB", (320, 224), (255, 0, 0)).save(payload, format="PNG")
    image = images.decode_image(payload.getvalue())
    pixels = preprocess_image(image, {"size": {"shortest_edge": 224}, "crop_size": {"width": 224, "height": 224},
                                       "resample": 3, "rescale_factor": 1 / 255,
                                       "image_mean": [0, 0, 0], "image_std": [1, 1, 1]})
    assert pixels.shape == (1, 3, 224, 224) and pixels.dtype == np.float32
    assert pixels[0, :, 111, 111].tolist() == [1, 0, 0]
    with pytest.raises(images.UnusableImage):
        images.decode_image(b"invalid")
    wide = BytesIO()
    Image.new("RGB", (22, 1)).save(wide, format="PNG")
    with pytest.raises(images.UnusableImage, match="dimensions"):
        images.decode_image(wide.getvalue())
    monkeypatch.setattr(images, "MAX_PIXELS", 4)
    with pytest.raises(images.UnusableImage, match="dimensions"):
        images.decode_image(payload.getvalue())


@pytest.mark.parametrize("status, payload, expected", [
    (302, b"", images.UnusableImage),
    (503, b"", images.ImageDownloadError),
    (200, b"abcde", images.UnusableImage),
])
def test_download_rejects_redirects_transient_failures_and_oversized_streams(status, payload, expected, monkeypatch):
    class Response(BytesIO):
        def getheader(self, _name):
            return None

    response = Response(payload)
    response.status = status
    monkeypatch.setattr(images, "MAX_BYTES", 4)
    with pytest.raises(expected):
        images.read_image_response(response, images.monotonic() + 10)


def test_jobs_reuse_a_vector_and_reject_claims_for_an_old_primary_image(checkout_db):
    sessions, (product_id, _) = checkout_db
    product_id = int(product_id)
    with sessions.begin() as session:
        image = ProductImage(product_id=product_id, position=0, url="https://m.media-amazon.com/old.jpg")
        session.add(image)
        session.flush()
        image_id = image.id
    assert backfill_image_jobs(sessions) == 1
    assert backfill_image_jobs(sessions) == 0
    now = datetime.now(UTC)
    with sessions.begin() as session:
        old = claim_image_job(session, now)
        assert old is not None and old.image_id == image_id
    with sessions.begin() as session:
        session.get(ProductImage, image_id).url = "https://m.media-amazon.com/new.jpg"
        assert reconcile_product(session, product_id, now)
    vector = [1.0] + [0.0] * (IMAGE_DIMENSIONS - 1)
    with sessions.begin() as session:
        assert not finish_image_job(session, old, now, vector=vector)
        fresh = claim_image_job(session, now)
        assert fresh is not None and fresh.input_hash != old.input_hash
    with sessions.begin() as session:
        assert finish_image_job(session, fresh, now, vector=vector)
    with sessions() as session:
        assert session.get(ProductImageEmbedding, (image_id, IMAGE_MODEL_VERSION)).input_hash == fresh.input_hash
        assert session.get(ProductImageEmbeddingJob, (product_id, IMAGE_MODEL_VERSION)) is None
    assert backfill_image_jobs(sessions) == 0
    with sessions.begin() as session:
        session.get(ProductImageEmbedding, (image_id, IMAGE_MODEL_VERSION)).embedding = [0.0] * IMAGE_DIMENSIONS
    assert backfill_image_jobs(sessions) == 1


def test_expired_lease_and_retry_exhaustion(checkout_db):
    sessions, (product_id, _) = checkout_db
    product_id = int(product_id)
    with sessions.begin() as session:
        session.add(ProductImage(product_id=product_id, position=0, url="https://m.media-amazon.com/retry.jpg"))
    assert backfill_image_jobs(sessions) == 1
    now = datetime.now(UTC)
    with sessions.begin() as session:
        abandoned = claim_image_job(session, now)
        assert abandoned is not None
    with sessions.begin() as session:
        assert claim_image_job(session, now + timedelta(seconds=1)) is None
    now += LEASE_DURATION
    for _ in range(4):
        with sessions.begin() as session:
            claim = claim_image_job(session, now)
            assert claim is not None
            assert not finish_image_job(session, abandoned, now, failure="test")
            assert finish_image_job(session, claim, now, failure="test")
        now += timedelta(minutes=5)
    with sessions.begin() as session:
        job = session.get(ProductImageEmbeddingJob, (product_id, IMAGE_MODEL_VERSION))
        assert job.attempts == 5 and job.next_attempt_at is None
        assert claim_image_job(session, now) is None
    assert backfill_image_jobs(sessions) == 0
    assert backfill_image_jobs(sessions, retry_failed=True) == 1
