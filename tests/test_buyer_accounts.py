import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from google.auth.exceptions import TransportError
from sqlalchemy import delete, func, select
from sqlalchemy.engine import make_url

from backend.app.database import get_session_factory
from backend.app.main import app
from backend.commerce.accounts import authentication, google_identity, queries
from backend.commerce.accounts.google_identity import get_google_verifier
from backend.commerce.accounts.models import AuthIdentity, SessionRecord, User

USERS = "/api/v1/users"
ME = f"{USERS}/me"
AUTH = "/api/v1/auth"
ORIGIN = {"Origin": "http://127.0.0.1:5173"}
PASSWORD = "a long original password"
NEW_PASSWORD = "a new long secure password"
SIGNING_KEY = "account-test-key-" * 4
COOKIE = authentication.REFRESH_COOKIE


@pytest.fixture(autouse=True)
def account_settings(monkeypatch):
    monkeypatch.setenv("EMARKET_APP_ORIGIN", ORIGIN["Origin"])
    monkeypatch.setenv("EMARKET_SECURE_COOKIES", "false")
    monkeypatch.setenv("EMARKET_JWT_SIGNING_KEY", SIGNING_KEY)
    monkeypatch.setenv("EMARKET_GOOGLE_CLIENT_ID", "controlled-google-client.apps.googleusercontent.com")
    monkeypatch.setenv("EMARKET_GOOGLE_CHALLENGE_SECRET", "google-test-nonce-key-" * 3)
    monkeypatch.setattr(authentication, "_limits", {})


@pytest.fixture
def google(monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_google_verifier, lambda: json.loads)


def buyer_input(email=None):
    return {"email": email or f"buyer-{uuid4().hex}@example.com", "full_name": "  Example Buyer  ", "password": PASSWORD}


def register(client, payload=None):
    result = client.post(USERS, headers=ORIGIN, json=payload or buyer_input())
    assert result.status_code == 201, result.text
    return result


def bearer(data):
    return {"Authorization": f"Bearer {data['access_token']}"}


def google_credential(client, purpose, subject, access=None):
    result = client.post(f"{AUTH}/google-challenge", headers=ORIGIN | (bearer(access) if access else {}),
                         json={"purpose": purpose})
    assert result.status_code == 200, result.text
    return {"credential": json.dumps({
        "nonce": result.json()["nonce"], "sub": subject, "email": "verified@example.com", "email_verified": True,
    })}


def test_registration_sign_in_logout_and_expiry(catalog, monkeypatch):
    client, database = catalog
    monkeypatch.setenv("EMARKET_SECURE_COOKIES", "true")
    payload = buyer_input(f"Mixed-{uuid4().hex}@Example.COM")
    registered = register(client, payload)
    assert "Secure" in registered.headers["Set-Cookie"]
    monkeypatch.setenv("EMARKET_SECURE_COOKIES", "false")
    data = registered.json()
    assert data["user"] == {"id": data["user"]["id"], "email": payload["email"].lower(),
                            "full_name": "Example Buyer", "role": "buyer", "google_linked": False}
    assert data["expires_in"] == 900
    assert registered.headers["Cache-Control"] == "no-store"
    cookie = registered.headers["Set-Cookie"]
    assert all(part in cookie for part in ("HttpOnly", "Path=/api/v1/auth", "SameSite=lax"))
    row = database.get(User, int(data["user"]["id"]))
    assert row.password_hash.startswith("$argon2id$") and authentication.verify_password(PASSWORD, row.password_hash)
    raw = client.cookies.get(COOKIE)
    sessions = database.scalars(select(SessionRecord).where(SessionRecord.user_id == row.id)).all()
    assert len(sessions) == 1 and sessions[0].token_hash == sha256(raw.encode("ascii")).hexdigest()
    assert client.get(ME).status_code == 401
    assert client.get(ME, headers=bearer(data)).json() == data["user"]
    assert client.get("/api/v1/categories").status_code == 200

    signed_in = client.post(f"{AUTH}/sessions", headers=ORIGIN, json={"email": payload["email"], "password": PASSWORD})
    assert signed_in.status_code == 201, signed_in.text
    assert signed_in.json()["user"] == data["user"]
    assert client.post(USERS, headers=ORIGIN, json=payload).status_code == 409
    assert client.delete(f"{AUTH}/sessions/current", headers=ORIGIN).status_code == 204
    assert client.get(ME, headers=bearer(signed_in.json())).status_code == 401
    assert client.get(ME, headers=bearer(data)).status_code == 200
    assert client.delete(f"{AUTH}/sessions/current", headers=ORIGIN).status_code == 204

    sessions[0].expires_at = datetime.now(UTC) - timedelta(days=1)
    database.commit()
    assert client.get(ME, headers=bearer(data)).status_code == 401


def test_invalid_passwords_origin_rate_limit_and_validation_redaction(catalog):
    client, database = catalog
    data = register(client).json()
    seller_email = database.scalar(select(User.email).where(User.role == "seller").limit(1))
    assert seller_email
    errors = []
    for email in (data["user"]["email"], "missing@example.com", seller_email):
        response = client.post(f"{AUTH}/sessions", headers=ORIGIN, json={"email": email, "password": "wrong password"})
        assert response.status_code == 401
        errors.append(response.json())
    assert errors[0] == errors[1] == errors[2]
    for origin in ({}, {"Origin": "https://another.example.com"}):
        assert client.post(USERS, headers=origin, json=buyer_input()).status_code == 403
        assert client.post(USERS, headers=origin | {"Content-Type": "application/json"}, content="{").status_code == 403

    secret = "sensitive sample secret"
    bad = client.post(USERS, headers=ORIGIN, json={"password": secret, "role": "admin", secret: secret})
    assert bad.status_code == 422
    assert secret not in bad.text and "admin" not in bad.text
    assert bad.headers["Cache-Control"] == "no-store"
    for _ in range(7):
        assert client.post(f"{AUTH}/sessions", headers=ORIGIN,
                           json={"email": "missing@example.com", "password": "wrong"}).status_code == 401
    limited = client.post(f"{AUTH}/sessions", headers=ORIGIN, json={"email": "missing@example.com", "password": "wrong"})
    assert limited.status_code == 429 and int(limited.headers["Retry-After"]) > 0


def test_jwt_verification_and_refresh_rotation(catalog):
    client, database = catalog
    original = register(client).json()
    raw = client.cookies.get(COOKIE)
    claims = jwt.decode(original["access_token"], SIGNING_KEY, algorithms=["HS256"],
                        issuer=authentication.ISSUER, audience=authentication.AUDIENCE)
    expiry = database.get(SessionRecord, int(claims["sid"])).expires_at
    for overrides, algorithm, key in [
        ({}, "HS256", "wrong-signing-key-" * 4),
        ({}, "HS512", SIGNING_KEY),
        ({"iss": "other"}, "HS256", SIGNING_KEY),
        ({"aud": "other"}, "HS256", SIGNING_KEY),
        ({"sub": str(int(claims["sub"]) + 1)}, "HS256", SIGNING_KEY),
        ({"exp": 1}, "HS256", SIGNING_KEY),
        ({"sid": None}, "HS256", SIGNING_KEY),
        ({"sid": "9" * 19}, "HS256", SIGNING_KEY),
    ]:
        token = jwt.encode(claims | overrides, key, algorithm=algorithm, headers={"typ": authentication.JWT_TYPE})
        assert client.get(ME, headers=bearer({"access_token": token})).status_code == 401

    refresh = client.post(f"{AUTH}/tokens", headers=ORIGIN)
    assert refresh.status_code == 200
    assert client.cookies.get(COOKIE) != raw
    assert refresh.json()["user"] == original["user"]
    database.expire_all()
    assert database.get(SessionRecord, int(claims["sid"])).expires_at == expiry
    failed = client.post(f"{AUTH}/tokens", headers=ORIGIN | {"Cookie": f"{COOKIE}={raw}"})
    assert failed.status_code == 401 and "Set-Cookie" not in failed.headers
    assert client.get(ME, headers=bearer(refresh.json())).status_code == 200


def test_change_password_replaces_all_sessions(catalog):
    client, _ = catalog
    first = register(client).json()
    raw_first = client.cookies.get(COOKIE)
    credentials = {"email": first["user"]["email"], "password": PASSWORD}
    second = client.post(f"{AUTH}/sessions", headers=ORIGIN, json=credentials).json()
    raw_second = client.cookies.get(COOKIE)
    route = f"{ME}/password"
    headers = ORIGIN | bearer(second)
    assert client.put(route, headers=headers, json={"current_password": "wrong", "new_password": NEW_PASSWORD}).status_code == 403
    assert client.put(route, headers=headers, json={"current_password": PASSWORD, "new_password": PASSWORD}).status_code == 422
    changed = client.put(route, headers=headers, json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert changed.status_code == 200, changed.text
    for token in (first, second):
        assert client.get(ME, headers=bearer(token)).status_code == 401
    for raw in (raw_first, raw_second):
        assert client.post(f"{AUTH}/tokens", headers=ORIGIN | {"Cookie": f"{COOKIE}={raw}"}).status_code == 401
    assert client.get(ME, headers=bearer(changed.json())).status_code == 200
    assert client.post(f"{AUTH}/sessions", headers=ORIGIN, json=credentials).status_code == 401
    assert client.post(f"{AUTH}/sessions", headers=ORIGIN, json=credentials | {"password": NEW_PASSWORD}).status_code == 201


def test_eight_character_minimum_for_registration_and_password_changes(catalog):
    client, _ = catalog
    payload = buyer_input() | {"password": "1234567"}
    assert client.post(USERS, headers=ORIGIN, json=payload).status_code == 422
    created = register(client, payload | {"password": "12345678"}).json()
    headers = ORIGIN | bearer(created)
    change = {"current_password": "12345678", "new_password": "abcdefg"}
    assert client.put(f"{ME}/password", headers=headers, json=change).status_code == 422
    assert client.put(f"{ME}/password", headers=headers, json=change | {"new_password": "abcdefgh"}).status_code == 200


def test_failed_session_insert_rolls_back_registration_and_password_change(catalog, monkeypatch):
    client, database = catalog
    existing = register(client).json()
    original = queries.add_session

    def fail_after_insert(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("Injected session failure")

    monkeypatch.setattr(queries, "add_session", fail_after_insert)
    payload = buyer_input()
    response = client.post(USERS, headers=ORIGIN, json=payload)
    assert response.status_code == 500 and response.headers["Cache-Control"] == "no-store"
    assert response.json() == {"detail": "Account request failed"}
    assert database.scalar(select(User).where(User.email == payload["email"])) is None
    response = client.put(f"{ME}/password", headers=ORIGIN | bearer(existing),
                          json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert response.status_code == 500
    assert client.get(ME, headers=bearer(existing)).status_code == 200
    row = database.get(User, int(existing["user"]["id"]))
    assert authentication.verify_password(PASSWORD, row.password_hash)


def test_google_explicit_link_preserves_buyer_and_rejects_conflicts(catalog, google):
    client, _ = catalog
    first = register(client).json()
    subject = uuid4().hex
    body = google_credential(client, "sign_in", subject)
    body["credential"] = json.dumps(json.loads(body["credential"]) | {"email": first["user"]["email"]})
    assert client.post(f"{AUTH}/sessions/google", headers=ORIGIN, json=body).status_code == 401
    link = f"{ME}/identities/google"
    for _ in range(2):
        body = google_credential(client, "link", subject, first)
        linked = client.post(link, headers=ORIGIN | bearer(first), json=body)
        assert linked.status_code == 200 and linked.json()["google_linked"]
    body = google_credential(client, "link", "another-subject", first)
    assert client.post(link, headers=ORIGIN | bearer(first), json=body).status_code == 409
    second = register(client).json()
    body = google_credential(client, "link", subject, second)
    assert client.post(link, headers=ORIGIN | bearer(second), json=body).status_code == 409

    assert client.delete(f"{AUTH}/sessions/current", headers=ORIGIN).status_code == 204
    body = google_credential(client, "sign_in", subject)
    signed_in = client.post(f"{AUTH}/sessions/google", headers=ORIGIN, json=body)
    assert signed_in.status_code == 201
    assert signed_in.json()["user"]["id"] == first["user"]["id"]


def test_google_invalid_challenges_and_verifier_failure_leave_state_intact(catalog, google, monkeypatch):
    client, database = catalog
    buyer = register(client).json()
    another_session = client.post(f"{AUTH}/sessions", headers=ORIGIN,
                                  json={"email": buyer["user"]["email"], "password": PASSWORD}).json()
    subject = uuid4().hex
    link = f"{ME}/identities/google"
    body = google_credential(client, "link", subject, buyer)
    assert client.post(link, headers=ORIGIN | bearer(buyer), json={"credential": ""}).status_code == 401
    assert client.post(link, headers=ORIGIN | bearer(another_session), json=body).status_code == 401
    assert client.post(f"{AUTH}/sessions/google", headers=ORIGIN, json=body).status_code == 401
    for change in ({"nonce": "wrong"}, {"email_verified": False}, {"sub": ""}):
        invalid = {"credential": json.dumps(json.loads(body["credential"]) | change)}
        assert client.post(link, headers=ORIGIN | bearer(buyer), json=invalid).status_code == 401
    with monkeypatch.context() as patch:
        patch.setattr(google_identity, "CHALLENGE_SECONDS", -1)
        assert client.post(link, headers=ORIGIN | bearer(buyer), json=body).status_code == 401

    def unavailable():
        def verify(_):
            raise google_identity.google_unavailable()
        return verify

    monkeypatch.setitem(app.dependency_overrides, get_google_verifier, unavailable)
    before = database.scalar(select(func.count()).select_from(SessionRecord))
    response = client.post(link, headers=ORIGIN | bearer(buyer), json=body)
    assert response.status_code == 503 and response.headers["Retry-After"] == "5"
    assert database.get(AuthIdentity, ("google", subject)) is None
    assert database.scalar(select(func.count()).select_from(SessionRecord)) == before


def test_google_sdk_uses_configured_audience_and_categorizes_errors(monkeypatch):
    def check(_token, transport, *, audience):
        assert audience == os.environ["EMARKET_GOOGLE_CLIENT_ID"]
        assert isinstance(transport, google_identity._TimedGoogleRequest)
        raise ValueError("Wrong audience")

    monkeypatch.setattr(google_identity.id_token, "verify_oauth2_token", check)
    with pytest.raises(Exception, match="Google could not verify") as wrong_audience:
        google_identity.verify_google_credential("controlled")
    assert wrong_audience.value.status_code == 401

    def offline(*args, **kwargs):
        raise TransportError("Unreachable")

    monkeypatch.setattr(google_identity.id_token, "verify_oauth2_token", offline)
    with pytest.raises(Exception, match="temporarily unavailable") as unreachable:
        google_identity.verify_google_credential("controlled")
    assert unreachable.value.status_code == 503


def test_concurrent_account_writes_commit_once(monkeypatch, google):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run committed concurrency checks")
    database_name = make_url(url).database
    app_database = make_url(os.environ["DATABASE_URL"]).database if "DATABASE_URL" in os.environ else "emarket"
    assert database_name and database_name.endswith("_test") and database_name != app_database
    monkeypatch.setenv("DATABASE_URL", url)
    payload, other_payload = buyer_input(), buyer_input()
    sessions = get_session_factory(url)

    def request(method, path, **options):
        with TestClient(app) as client:
            return client.request(method, path, **options)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda _: request("POST", USERS, headers=ORIGIN, json=payload), range(2)))
            assert sorted(response.status_code for response in replies) == [201, 409]
            created = next(response for response in replies if response.status_code == 201)
            raw = created.cookies.get(COOKIE)
            replies = list(pool.map(lambda _: request(
                "POST", f"{AUTH}/tokens", headers=ORIGIN | {"Cookie": f"{COOKIE}={raw}"},
            ), range(2)))
            assert sorted(response.status_code for response in replies) == [200, 401]
            active = next(response for response in replies if response.status_code == 200).json()
            replies = list(pool.map(lambda _: request(
                "PUT", f"{ME}/password", headers=ORIGIN | bearer(active),
                json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
            ), range(2)))
            assert sorted(response.status_code for response in replies) in ([200, 401], [200, 403])
            updated = next(response for response in replies if response.status_code == 200).json()

            other = request("POST", USERS, headers=ORIGIN, json=other_payload).json()
            subject = uuid4().hex

            def link(data):
                with TestClient(app) as client:
                    body = google_credential(client, "link", subject, data)
                    return client.post(f"{ME}/identities/google", headers=ORIGIN | bearer(data), json=body)

            replies = list(pool.map(link, [updated, other]))
            assert sorted(response.status_code for response in replies) == [200, 409]
            with sessions() as session:
                owner = session.get(AuthIdentity, ("google", subject))
                linked = next(response.json() for response in replies if response.status_code == 200)
                assert owner.user_id == int(linked["id"])
    finally:
        with sessions.begin() as session:
            ids = select(User.id).where(User.email.in_([payload["email"], other_payload["email"]]))
            session.execute(delete(AuthIdentity).where(AuthIdentity.user_id.in_(ids)))
            session.execute(delete(SessionRecord).where(SessionRecord.user_id.in_(ids)))
            session.execute(delete(User).where(User.id.in_(ids)))
