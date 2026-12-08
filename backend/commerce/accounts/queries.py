from datetime import datetime

from sqlalchemy import exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .models import AuthIdentity, SessionRecord, User


def add_buyer(session: Session, email: str, full_name: str, password_hash: str) -> User | None:
    return session.scalar(
        insert(User).values(email=email, full_name=full_name, password_hash=password_hash, role="buyer")
        .on_conflict_do_nothing(index_elements=[User.email]).returning(User)
    )


def get_user_by_email(session: Session, email: str) -> User | None:
    return session.scalar(select(User).where(User.email == email))


def add_staff_user(session: Session, email: str, full_name: str, role: str, password_hash: str) -> User | None:
    return session.scalar(
        insert(User).values(email=email, full_name=full_name, password_hash=password_hash, role=role)
        .on_conflict_do_nothing(index_elements=[User.email]).returning(User)
    )


def get_active_session(session: Session, user_id: int, session_id: int, *, lock: bool = False) -> User | None:
    query = (
        select(User).join(SessionRecord, SessionRecord.user_id == User.id)
        .where(User.id == user_id, SessionRecord.id == session_id,
               SessionRecord.revoked_at.is_(None))
    )
    if not lock:
        return session.scalar(query.where(SessionRecord.expires_at > func.clock_timestamp()))
    row = session.execute(query.add_columns(SessionRecord.expires_at).with_for_update(of=SessionRecord)).one_or_none()
    # Check expiry after any wait for the session row lock.
    if row is None or row.expires_at <= session.scalar(select(func.clock_timestamp())):
        return None
    return row[0]


def add_session(session: Session, user_id: int, token_hash: str, expires_at: datetime) -> SessionRecord:
    row = SessionRecord(user_id=user_id, token_hash=token_hash, expires_at=expires_at)
    session.add(row)
    session.flush()
    return row


def rotate_refresh_token(session: Session, old_hash: str, new_hash: str) -> SessionRecord | None:
    return session.scalar(
        update(SessionRecord)
        .where(SessionRecord.token_hash == old_hash,
               SessionRecord.revoked_at.is_(None), SessionRecord.expires_at > func.now())
        .values(token_hash=new_hash).returning(SessionRecord)
    )


def revoke_session(session: Session, token_hash: str) -> None:
    session.execute(
        update(SessionRecord).where(SessionRecord.token_hash == token_hash, SessionRecord.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )


def revoke_user_sessions(session: Session, user_id: int) -> None:
    session.execute(
        update(SessionRecord).where(SessionRecord.user_id == user_id, SessionRecord.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )


def google_linked(session: Session, user_id: int) -> bool:
    return bool(session.scalar(select(exists().where(
        AuthIdentity.user_id == user_id, AuthIdentity.provider == "google",
    ))))


def get_google_identity(session: Session, subject: str) -> AuthIdentity | None:
    return session.get(AuthIdentity, ("google", subject))


def add_google_identity(session: Session, user_id: int, subject: str) -> bool:
    return session.scalar(
        insert(AuthIdentity).values(provider="google", provider_subject=subject, user_id=user_id)
        .on_conflict_do_nothing().returning(AuthIdentity.user_id)
    ) is not None
