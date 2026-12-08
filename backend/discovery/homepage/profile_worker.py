import logging
from datetime import UTC, datetime
from threading import Event

import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from backend.discovery.search.phrase_embeddings import cache_query_embeddings

from .profile_queries import due_profile_ids, initialize_profiles, load_profile_inputs, publish_profile
from .profiles import build_interest_vector, qualifies, unit_vector
from .query_embeddings import fetch_query_embedding

logger = logging.getLogger(__name__)


def rebuild_profile(sessions: sessionmaker[Session], client: httpx.Client, shopper_id: int) -> None:
    started = datetime.now(UTC)
    with sessions.begin() as session:
        session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        inputs = load_profile_inputs(session, shopper_id, started)

    products = {key: vector for key, value in inputs.product_vectors.items()
                if (vector := unit_vector(value)) is not None}
    phrases = {key: vector for key, value in inputs.phrase_vectors.items()
               if (vector := unit_vector(value)) is not None}
    # Search-only profiles stay unqualified and need no inference until product activity qualifies them.
    eligible = qualifies(inputs.evidence, products, started.date())
    new_vectors = {}
    if eligible:
        for phrase_id, text in list(inputs.uncached_phrases.items())[:4]:
            vector = fetch_query_embedding(client, text)
            if vector is None:
                break
            new_vectors[phrase_id] = vector
            normalized = unit_vector(vector)
            if normalized is not None:
                phrases[phrase_id] = normalized

    ready = build_interest_vector(inputs.evidence, products, phrases, started.date())
    retry = eligible and len(new_vectors) < len(inputs.uncached_phrases)
    with sessions.begin() as session:
        cache_query_embeddings(session, new_vectors)
        publish_profile(session, shopper_id, inputs, ready, datetime.now(UTC), retry)


def maintain_profiles(sessions: sessionmaker[Session], stop: Event) -> None:
    initialized = False
    with httpx.Client(timeout=httpx.Timeout(0.8, connect=0.3), trust_env=False) as client:
        while not stop.is_set():
            try:
                if not initialized:
                    with sessions.begin() as session:
                        initialize_profiles(session, datetime.now(UTC))
                    initialized = True
                with sessions() as session:
                    due = due_profile_ids(session, datetime.now(UTC))
            except SQLAlchemyError as exc:
                logger.warning("recommendation_schedule_retry error=%s", type(exc).__name__)
                stop.wait(5)
                continue

            if due:
                logger.info("recommendation_profiles_due count=%d", len(due))
            for shopper_id in due:
                if stop.is_set():
                    break
                try:
                    rebuild_profile(sessions, client, shopper_id)
                except (SQLAlchemyError, ValueError) as exc:
                    logger.warning("recommendation_profile_retry error=%s", type(exc).__name__)
            stop.wait(5)
