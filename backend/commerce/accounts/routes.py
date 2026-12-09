from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from . import authentication as auth
from . import service
from .authentication import BEARER_CREDENTIALS, BUYER, REFRESH_TOKEN, SESSION, USER
from .google_identity import (
    CHALLENGE_COOKIE, CHALLENGE_PATH, CHALLENGE_SECONDS, GoogleVerifier, create_google_challenge,
    get_google_verifier, verified_google_subject,
)
from .models import User
from .schemas import (
    AccountError, AccountValidationError, BuyerProfile, BuyerSession, ChangePasswordRequest,
    GoogleChallengeRequest, GoogleChallengeResponse, GoogleCredentialRequest, PasswordLoginRequest, RegisterRequest,
)

router = APIRouter(prefix="/api/v1", tags=["Accounts"])
LIMITED_WRITE = [Depends(auth.limit_account_attempts)]
ERRORS = {
    401: {"model": AccountError, "description": "Authentication failed"},
    403: {"model": AccountError, "description": "Account action is forbidden"},
    409: {"model": AccountError, "description": "An account or identity already exists"},
    422: {"model": AccountValidationError, "description": "Invalid account input"},
    429: {"model": AccountError, "description": "Too many attempts",
          "headers": {"Retry-After": {"schema": {"type": "integer"}}}},
    500: {"model": AccountError, "description": "Unexpected account error"},
    503: {"model": AccountError, "description": "Account service or Google temporarily unavailable"},
}
GOOGLE_VERIFIER = Annotated[GoogleVerifier, Depends(get_google_verifier)]
GOOGLE_CHALLENGE_PARAMETER = {"parameters": [{
    "name": CHALLENGE_COOKIE, "in": "cookie", "required": True, "schema": {"type": "string"},
}]}


def _responses(*statuses: int, success: int = 200, cookie: bool = False) -> dict:
    headers = {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}
    if cookie:
        headers["Set-Cookie"] = {"schema": {"type": "string"}}
    return {success: {"headers": headers}, **{status: ERRORS[status] for status in (*statuses, 500)}}


def _set_cookie(response: Response, name: str, value: str, path: str, max_age: int) -> None:
    response.set_cookie(name, value, max_age=max_age, path=path, httponly=True,
                        secure=auth.secure_cookies(), samesite="lax")


def _clear_cookie(response: Response, name: str, path: str) -> None:
    response.delete_cookie(name, path=path, httponly=True, secure=auth.secure_cookies(), samesite="lax")


def _send_session(response: Response, issued: service.IssuedSession) -> BuyerSession:
    _set_cookie(response, auth.REFRESH_COOKIE, issued.refresh_token, auth.REFRESH_PATH, issued.refresh_seconds)
    return issued.response


@router.post("/users", status_code=201, operation_id="registerBuyer", dependencies=LIMITED_WRITE,
             responses=_responses(403, 409, 422, 429, 503, success=201, cookie=True))
def register_buyer(body: RegisterRequest, response: Response, session: SESSION) -> BuyerSession:
    return _send_session(response, service.register_buyer(session, body))


@router.post("/auth/sessions", status_code=201, operation_id="signInWithPassword", dependencies=LIMITED_WRITE,
             responses=_responses(401, 403, 422, 429, 503, success=201, cookie=True))
def sign_in_with_password(body: PasswordLoginRequest, response: Response, session: SESSION) -> BuyerSession:
    return _send_session(response, service.sign_in_with_password(session, body))


@router.post("/auth/tokens", operation_id="refreshSession", responses=_responses(401, 403, 503, cookie=True))
def refresh_session(response: Response, session: SESSION, refresh_token: REFRESH_TOKEN) -> BuyerSession:
    return _send_session(response, service.refresh_session(session, refresh_token))


@router.get("/users/me", operation_id="getMyProfile", responses=_responses(401, 403, 503))
def get_buyer_profile(account: USER, session: SESSION) -> BuyerProfile:
    user = session.get(User, account.user_id)
    if user is None:
        raise auth.unauthorized()
    return service.buyer_profile(session, user)


@router.put("/users/me/password", operation_id="changePassword", dependencies=LIMITED_WRITE,
            responses=_responses(401, 403, 422, 429, 503, cookie=True))
def change_password(body: ChangePasswordRequest, response: Response, account: USER, session: SESSION) -> BuyerSession:
    return _send_session(response, service.change_password(session, account, body))


@router.delete("/auth/sessions/current", status_code=204, operation_id="signOut", response_class=Response,
               responses=_responses(403, 503, success=204, cookie=True), openapi_extra={"security": [{}]})
def sign_out(session: SESSION, refresh_token: REFRESH_TOKEN) -> Response:
    service.sign_out(session, refresh_token)
    response = Response(status_code=204)
    _clear_cookie(response, auth.REFRESH_COOKIE, auth.REFRESH_PATH)
    return response


@router.post("/auth/google-challenge", operation_id="startGoogleChallenge", dependencies=LIMITED_WRITE,
             responses=_responses(401, 403, 422, 429, 503, cookie=True), openapi_extra={"security": [{}]})
def start_google_challenge(
    body: GoogleChallengeRequest, response: Response, session: SESSION, credentials: BEARER_CREDENTIALS,
) -> GoogleChallengeResponse:
    buyer = None
    if body.purpose == "link":
        buyer = auth.get_current_buyer(credentials, session)
    challenge = create_google_challenge(body.purpose, buyer)
    _set_cookie(response, CHALLENGE_COOKIE, challenge.cookie, CHALLENGE_PATH, CHALLENGE_SECONDS)
    return GoogleChallengeResponse(nonce=challenge.nonce)


@router.post("/auth/sessions/google", status_code=201, operation_id="signInWithGoogle", dependencies=LIMITED_WRITE,
             responses=_responses(401, 403, 422, 429, 503, success=201, cookie=True),
             openapi_extra=GOOGLE_CHALLENGE_PARAMETER)
def sign_in_with_google(body: GoogleCredentialRequest, request: Request, response: Response,
                        session: SESSION, verifier: GOOGLE_VERIFIER) -> BuyerSession:
    challenge = request.cookies.get(CHALLENGE_COOKIE)
    subject = verified_google_subject(body.credential.get_secret_value(), challenge, "sign_in", None, verifier)
    issued = service.sign_in_with_google(session, subject)
    _clear_cookie(response, CHALLENGE_COOKIE, CHALLENGE_PATH)
    return _send_session(response, issued)


@router.post("/users/me/identities/google", operation_id="linkGoogleIdentity", dependencies=LIMITED_WRITE,
             responses=_responses(401, 403, 409, 422, 429, 503, cookie=True), openapi_extra=GOOGLE_CHALLENGE_PARAMETER)
def link_google_identity(body: GoogleCredentialRequest, request: Request, response: Response,
                         buyer: BUYER, session: SESSION, verifier: GOOGLE_VERIFIER) -> BuyerProfile:
    session.rollback()
    challenge = request.cookies.get(CHALLENGE_COOKIE)
    subject = verified_google_subject(body.credential.get_secret_value(), challenge, "link", buyer, verifier)
    profile = service.link_google_identity(session, buyer, subject)
    _clear_cookie(response, CHALLENGE_COOKIE, CHALLENGE_PATH)
    return profile
