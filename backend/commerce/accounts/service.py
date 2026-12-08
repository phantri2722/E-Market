from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from . import authentication as auth
from . import queries
from .authentication import CurrentBuyer, CurrentUser
from .models import SessionRecord, User
from .schemas import BuyerProfile, BuyerSession, ChangePasswordRequest, PasswordLoginRequest, RegisterRequest

SESSION_DURATION = timedelta(days=7)


@dataclass(frozen=True)
class IssuedSession:
    response: BuyerSession
    refresh_token: str
    refresh_seconds: int


def buyer_profile(session: Session, user: User) -> BuyerProfile:
    return BuyerProfile(id=str(user.id), email=user.email, full_name=user.full_name, role=user.role,
                        google_linked=queries.google_linked(session, user.id))


def create_staff_user(session: Session, email: str, full_name: str, role: str, password: str) -> User:
    """Create a seller or admin account. Used by the admin API and the bootstrap command."""
    if role not in {"seller", "admin"}:
        raise ValueError("Staff accounts are sellers or admins")
    user = queries.add_staff_user(session, email, full_name, role, auth.hash_password(password))
    if user is None:
        raise HTTPException(409, "That email address is already registered")
    return user


def _credentials(session: Session, user: User, row: SessionRecord, token: str, key: str) -> IssuedSession:
    access_token, expires_in, refresh_seconds = auth.issue_access_token(key, user.id, row.id, row.expires_at)
    profile = buyer_profile(session, user)
    return IssuedSession(BuyerSession(access_token=access_token, expires_in=expires_in, user=profile),
                         token, refresh_seconds)


def create_session(session: Session, user: User, key: str) -> IssuedSession:
    token, digest = auth.new_refresh_token()
    row = queries.add_session(session, user.id, digest, datetime.now(UTC) + SESSION_DURATION)
    issued = _credentials(session, user, row, token, key)
    session.commit()
    return issued


def register_buyer(session: Session, body: RegisterRequest) -> IssuedSession:
    key = auth.jwt_signing_key()
    password_hash = auth.hash_password(body.password.get_secret_value())
    user = queries.add_buyer(session, body.email, body.full_name, password_hash)
    if user is None:
        raise HTTPException(409, "That email address is already registered")
    return create_session(session, user, key)


def sign_in_with_password(session: Session, body: PasswordLoginRequest) -> IssuedSession:
    """Sign in a buyer, seller, or admin. Accounts without a password (such as seeded shop
    accounts that were never activated) fail the same generic credential check."""
    key = auth.jwt_signing_key()
    user = queries.get_user_by_email(session, body.email)
    user_id = user.id if user else None
    password_hash = user.password_hash if user else None
    session.rollback()
    invalid = "Email or password is incorrect"
    if not auth.verify_password(body.password.get_secret_value(), password_hash) or user_id is None:
        raise auth.unauthorized(invalid)
    user = session.get(User, user_id, with_for_update=True)
    if not user or user.password_hash != password_hash:
        raise auth.unauthorized(invalid)
    return create_session(session, user, key)


def refresh_session(session: Session, previous_token: str | None) -> IssuedSession:
    if not previous_token or not auth.valid_refresh_token(previous_token):
        raise auth.unauthorized()
    key = auth.jwt_signing_key()
    token, digest = auth.new_refresh_token()
    row = queries.rotate_refresh_token(session, auth.hash_refresh_token(previous_token), digest)
    if row is None:
        raise auth.unauthorized()
    user = session.get(User, row.user_id)
    if user is None:
        raise auth.unauthorized()
    issued = _credentials(session, user, row, token, key)
    session.commit()
    return issued


def sign_out(session: Session, token: str | None) -> None:
    if token and auth.valid_refresh_token(token):
        queries.revoke_session(session, auth.hash_refresh_token(token))
        session.commit()


def change_password(session: Session, buyer: CurrentBuyer | CurrentUser, body: ChangePasswordRequest) -> IssuedSession:
    key = auth.jwt_signing_key()
    user = session.get(User, buyer.user_id)
    previous_hash = user.password_hash if user else None
    session.rollback()

    current_password = body.current_password.get_secret_value()
    new_password = body.new_password.get_secret_value()
    if not auth.verify_password(current_password, previous_hash):
        raise HTTPException(403, "Current password is incorrect")
    if new_password == current_password:
        raise HTTPException(422, "Choose a password different from your current password")
    new_hash = auth.hash_password(new_password)

    user = session.get(User, buyer.user_id, with_for_update=True)
    if not user or user.password_hash != previous_hash:
        raise auth.unauthorized()
    if queries.get_active_session(session, buyer.user_id, buyer.session_id, lock=True) is None:
        raise auth.unauthorized()
    user.password_hash = new_hash
    queries.revoke_user_sessions(session, user.id)
    return create_session(session, user, key)


def link_google_identity(session: Session, buyer: CurrentBuyer, subject: str) -> BuyerProfile:
    user = session.get(User, buyer.user_id, with_for_update=True)
    if not user or user.role != "buyer" or queries.get_active_session(
        session, buyer.user_id, buyer.session_id, lock=True,
    ) is None:
        raise auth.unauthorized()
    if not queries.add_google_identity(session, user.id, subject):
        identity = queries.get_google_identity(session, subject)
        if identity is None or identity.user_id != user.id:
            raise HTTPException(409, "A different Google link already exists")
    profile = buyer_profile(session, user)
    session.commit()
    return profile


def sign_in_with_google(session: Session, subject: str) -> IssuedSession:
    key = auth.jwt_signing_key()
    identity = queries.get_google_identity(session, subject)
    user = session.get(User, identity.user_id, with_for_update=True) if identity else None
    if not user or user.role != "buyer":
        raise auth.unauthorized("Sign in with email and link your Google account first")
    return create_session(session, user, key)
