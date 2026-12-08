from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.messaging.outbox import append_event

from .models import SearchPhrase, SearchSubmission
from .phrase_embeddings import normalize_phrase
from .schemas import SearchSubmissionInput


def record_submission(session: Session, submission: SearchSubmissionInput, shopper_id: int | None = None) -> bool:
    normalized = normalize_phrase(submission.query)
    phrase_id = session.scalar(
        insert(SearchPhrase)
        .values(normalized_phrase=normalized)
        .on_conflict_do_nothing(index_elements=[SearchPhrase.normalized_phrase])
        .returning(SearchPhrase.id)
    )
    if phrase_id is None:
        phrase_id = session.scalar(select(SearchPhrase.id).where(SearchPhrase.normalized_phrase == normalized))

    inserted_id = session.scalar(
        insert(SearchSubmission)
        .values(id=submission.submission_id, phrase_id=phrase_id, query=submission.query, shopper_id=shopper_id)
        .on_conflict_do_nothing(index_elements=[SearchSubmission.id])
        .returning(SearchSubmission.id)
    )
    if inserted_id is None:
        existing = session.get(SearchSubmission, submission.submission_id)
        return existing is not None and existing.query == submission.query and existing.shopper_id == shopper_id

    append_event(session, "search.submitted", {"submission_id": str(inserted_id)})
    return True
