from datetime import UTC, datetime, timedelta

import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.app.main import app
from backend.commerce.catalog.models import Category, Inventory, Product
from backend.discovery.homepage.models import ShopperProfile
from backend.discovery.search.embeddings import MODEL_VERSION
from backend.discovery.search.models import DailySearchPhraseCount, SearchPhrase, SearchPhraseEmbedding, SearchSubmission
from backend.discovery.search.phrase_embeddings import pending_category_phrases, store_category_phrases
from backend.messaging.outbox import OutboxEvent

from test_buyer_checkout import checkout_db, register
from test_interest_profiles import axis

PATH = "/api/v1/search/hint"


def test_category_backfill_is_normalized_idempotent_and_creates_no_activity(checkout_db):
    sessions, _ = checkout_db
    with sessions.begin() as session:
        session.add_all([
            Category(slug="another-accessories", name=" ACCESSORIES "),
            Category(slug="audio", name="Audio   Equipment"),
            SearchPhrase(normalized_phrase="accessories"),
        ])

    class Encoder:
        def encode(self, phrases):
            assert phrases == ["accessories", "audio equipment"]
            return np.stack([axis(0), axis(1)])

    phrases = pending_category_phrases(sessions)
    store_category_phrases(sessions, Encoder(), phrases)
    store_category_phrases(sessions, Encoder(), phrases)
    assert pending_category_phrases(sessions) == []
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(SearchPhrase)) == 2
        assert session.scalar(select(func.count()).select_from(SearchPhraseEmbedding)) == 2
        for model in (SearchSubmission, DailySearchPhraseCount, OutboxEvent):
            assert session.scalar(select(func.count()).select_from(model)) == 0


def test_hint_checks_buyer_model_availability_and_recent_phrase_popularity(checkout_db):
    sessions, (first, second) = checkout_db
    now = datetime.now(UTC)
    today = now.date()
    with TestClient(app) as client:
        denied = client.get(PATH)
        assert denied.status_code == 401 and denied.headers["Cache-Control"] == "no-store"
        buyer_id, buyer = register(client)
        _, other = register(client)

        def hint(headers):
            response = client.get(PATH, headers=headers)
            assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
            return response.json()["category"]

        assert hint(buyer) is None
        with sessions.begin() as session:
            headphones = Category(slug="headphones", name="Headphones")
            session.add_all([headphones, SearchPhrase(normalized_phrase="accessories"),
                             SearchPhrase(normalized_phrase="headphones")])
            session.flush()
            session.get(Product, int(second)).category_id = headphones.id
            phrase_ids = dict(session.execute(select(SearchPhrase.normalized_phrase, SearchPhrase.id)).all())
            session.add_all([
                SearchPhraseEmbedding(phrase_id=phrase_id, model_version=MODEL_VERSION, embedding=axis(1).tolist())
                for phrase_id in phrase_ids.values()
            ])
            session.add(ShopperProfile(
                shopper_id=buyer_id, text_model_version=MODEL_VERSION, interest_embedding=axis(1).tolist(),
                valid_until=now + timedelta(days=1), calculated_at=now,
            ))
            session.add(DailySearchPhraseCount(
                phrase_id=phrase_ids["headphones"], utc_day=today - timedelta(days=30), submissions=100,
            ))
        assert hint(buyer) == "Accessories"
        assert hint(other | {"X-Buyer-Id": str(buyer_id)}) is None

        with sessions.begin() as session:
            session.add(DailySearchPhraseCount(
                phrase_id=phrase_ids["headphones"], utc_day=today - timedelta(days=29), submissions=2,
            ))
        assert hint(buyer) == "Headphones"

        with sessions.begin() as session:
            session.get(SearchPhraseEmbedding, (phrase_ids["headphones"], MODEL_VERSION)).embedding = (
                (axis(0) + axis(1)).tolist()
            )
        assert hint(buyer) == "Accessories"
        with sessions.begin() as session:
            session.get(SearchPhraseEmbedding, (phrase_ids["accessories"], MODEL_VERSION)).embedding = axis(0).tolist()
        assert hint(buyer) == "Headphones"
        with sessions.begin() as session:
            session.get(Inventory, int(second)).quantity = 0
        assert hint(buyer) is None
        with sessions.begin() as session:
            profile = session.get(ShopperProfile, buyer_id)
            session.get(Inventory, int(second)).quantity = 2
            profile.text_model_version = "old-model"
        assert hint(buyer) is None
        with sessions.begin() as session:
            profile = session.get(ShopperProfile, buyer_id)
            profile.text_model_version = MODEL_VERSION
            profile.needs_revalidation = True
        assert hint(buyer) is None
        with sessions.begin() as session:
            profile = session.get(ShopperProfile, buyer_id)
            profile.needs_revalidation = False
            profile.valid_until = now - timedelta(seconds=1)
        assert hint(buyer) is None
        with sessions.begin() as session:
            session.get(ShopperProfile, buyer_id).valid_until = now + timedelta(days=1)
            category = session.scalar(select(Category).where(Category.slug == "headphones"))
            category.name = "Audio accessories"
        assert hint(buyer) is None
        assert client.get("/openapi.json").json()["paths"][PATH]["get"]["security"] == [{"BuyerAccessToken": []}]
