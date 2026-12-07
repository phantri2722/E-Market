---
goal: 'Implement buyer registration, sessions, and Google sign-in'
version: '1.0'
date_created: '2026-12-07'
last_updated: '2026-12-07'
owner: 'E-Market'
status: 'Planned'
tags: ['feature', 'accounts', 'buyer', 'authentication']
---

# Introduction

![Status: Planned](https://img.shields.io/badge/status-Planned-blue)

This plan covers the buyer account portion of **Phase 3, TASK-005** in the [system roadmap](feature-system-1.md). A guest can create a buyer account with email and password. An authenticated buyer can view their own account, link a verified Google identity, and end their current session. A returning buyer can sign in using the linked Google identity and reach the same account. [Deferred seller and admin work](../docs/e-market/defer.md)

## 1. Requirements & Constraints

- **REQ-001**: Register buyers by unique normalized email and sign them in after registration. Return the same response for an incorrect password, an unknown email, and an account without buyer password access.
- **REQ-002**: Read the active buyer from the current server-side session. Expire sessions seven days after issuance. Revoke the current session on logout and clear its browser cookie.
- **REQ-003**: Link Google from an authenticated buyer session. Resolve later Google sign-ins by the verified provider and subject in `auth_identities`. Keep the existing buyer ID across both methods. Return a retryable error if Google is unavailable.
- **REQ-004**: Keep catalog browsing and search available to guests. Provide React pages for registration, sign-in, and the buyer's own account.
- **CON-001**: Reuse the PostgreSQL tables `users`, `sessions`, and `auth_identities` from `database/migrations/001_catalog.sql`. Map them with SQLAlchemy ORM and `backend/app/database.py`. Store bigint IDs as decimal strings in public JSON. Public registration always assigns the `buyer` role.
- **CON-002**: Add account routes to the public FastAPI app under `/api`. Update `docs/e-market/openapi.yaml` in every implementation phase that changes a public contract. Export it with `python -m scripts.export_openapi`.
- **CON-003**: Use the old accounts folder as a source for email and name validation, random token generation and hashing, SQLAlchemy lookups and revocation, duplicate registration handling, and the Google verifier. Keep the new code in `backend/commerce/accounts/` and use the current app's session lifecycle.
- **SEC-001**: Use Argon2id with a per-password salt and a maintained library. Use the same password verification path for valid accounts and a dummy hash for unavailable password accounts. Protect credentials and tokens in logs, 422 responses, and OpenAPI examples. [OWASP password storage guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)
- **SEC-002**: Generate each session token with `secrets.token_urlsafe(48)` and persist its SHA-256 digest. Send the token only in the host-only `emarket_session` cookie with `HttpOnly`, `SameSite=Lax`, `Path=/api`, and `Secure` enabled by default. Check the exact configured storefront `Origin` on all account writes. Reject absent or mismatched origins with 403. Set `Cache-Control: no-store` on account responses, including errors. [OWASP session management guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) [OWASP CSRF guidance](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)
- **SEC-003**: Verify the Google ID token using Google's library, its configured web client ID, and Google's signing keys. Require a verified email, a nonempty subject, and a nonce matching the browser's recent challenge. Bind link challenges to the current marketplace session. [Google server-side ID token verification](https://developers.google.com/identity/sign-in/web/backend-auth) [Google Identity Services JavaScript reference](https://developers.google.com/identity/gsi/web/reference/js-reference)
- **SEC-004**: Rate-limit registration, password sign-in, Google challenges, Google sign-in, and Google linking. Apply a bounded in-process limit of 10 attempts per client IP per operation in 60 seconds for the initial single public API process. Return 429 with `Retry-After`. Use the connection IP from ASGI and configure Uvicorn to trust forwarding headers only from the known storefront proxy.

### Public API contract

`BuyerProfile` contains `id` as a decimal string, `email`, `full_name`, `role` set to `buyer`, and `google_linked` as a boolean. Routes that issue a session return this profile and set the session cookie after the database commit succeeds. Return errors with a `detail` string. A 422 can also include an `errors` list with a known schema field or the generic `body` label and an approved error code for each issue.

| Method and path | Request and behavior | Success |
| --- | --- | --- |
| `POST /api/users` | JSON `{email, password, full_name}`. Normalize email with deliverability checks disabled, then lowercase it. Trim the name and require 1–100 characters. Require 15–128 Unicode code points for new passwords. Keep password input as entered. Reject unknown fields. A duplicate normalized email returns 409. | 201 with `BuyerProfile` and a new session cookie |
| `POST /api/auth/sessions` | JSON `{email, password}`. Apply the same email normalization. Accept 1–128 password code points for verification. Return a generic 401 for invalid credentials or unavailable buyer password access. | 201 with `BuyerProfile` and a new session cookie |
| `GET /api/users/me` | Require a valid buyer session. Return 401 for an absent, unknown, expired, or revoked token and 403 for a valid non-buyer session. The session identifies the account. | 200 with `BuyerProfile` |
| `DELETE /api/auth/sessions/current` | Revoke the session indicated by the cookie and clear the cookie using the same path. Repeated calls and calls with a missing, expired, or unknown token return 204. If the database is unavailable, return 503 so the buyer can retry logout. | 204 with an empty body |
| `POST /api/auth/google-challenge` | JSON `{purpose}`, either `sign_in` or `link`. Require a valid buyer session for `link`. Set a signed, five-minute `emarket_google_challenge` cookie with the session cookie's security attributes. The signed contents carry the nonce, purpose, and the marketplace session ID for linking. | 200 with `{nonce}` |
| `POST /api/auth/sessions/google` | JSON `{credential}`. Verify the token and a `sign_in` challenge. Look up the linked buyer by provider and subject. Return 401 with guidance to use email sign-in and link Google when no identity is linked. | 201 with `BuyerProfile` and a new session cookie |
| `POST /api/users/me/identities/google` | JSON `{credential}`. Verify the token and a `link` challenge bound to the active buyer session. Linking the same identity to the same buyer returns the linked profile. Return 409 when that identity belongs to another buyer or a different Google identity is already linked to this buyer. | 200 with `BuyerProfile` |

Google credential bodies have a maximum of 8,192 characters. For a malformed, expired, or mismatched challenge or credential, return 401. Return 503 with a retryable message when Google is unconfigured or the verification transport fails. Request a fresh challenge for each new attempt and clear its cookie after a successful Google exchange. On each exchange, validate the challenge before requesting Google keys. Finish provider verification before opening a write transaction, then confirm that the link session is still active before writing.

### Storage and transaction behavior

| Operation | PostgreSQL behavior |
| --- | --- |
| Registration | Hash the password before the database write. Insert the buyer and session in one transaction. Resolve simultaneous registration attempts through the unique email constraint and return one 201 and one 409. |
| Password sign-in | Read the account and verify the password. Create a new session only after verifying the password and buyer role. Store an absolute UTC expiration. Keep sessions independent across browsers. |
| Session lookup and logout | Join the matching session digest to its user and require `revoked_at IS NULL` and `expires_at > now()`. Revoke by digest with a conditional update. Resolve the authenticated user through this lookup for future protected buyer routes. |
| Google linking | Use the existing unique constraints on `(provider, provider_subject)` and `(user_id, provider)`. Read the conflicting row after an insert conflict to distinguish a repeat of the same link from a conflicting link. Keep identity linking within the current buyer account. |
| Google sign-in | Read the linked buyer by `(provider, provider_subject)` and insert a new session. Resolve the account solely by the stored identity. |

## 2. Implementation Steps

### Implementation Phase 1

- **GOAL-001**: A buyer can register, sign in again, read their own profile, and revoke or expire a session through the public API. The relevant PostgreSQL tests and public OpenAPI check pass.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-001 | Add `User`, `SessionRecord`, and `AuthIdentity` in `backend/commerce/accounts/models.py`. Add `get_buyer_by_email`, `get_active_session`, `add_session`, `revoke_session`, and Google identity queries in `queries.py`. Verify the mappings against migration 001 and a database with existing demo seller accounts. | | |
| TASK-002 | Add `RegisterRequest`, `PasswordLoginRequest`, `BuyerProfile`, and safe error schemas in `backend/commerce/accounts/schemas.py`. Add `hash_password`, `verify_password`, `new_session_token`, and `hash_session_token` in `authentication.py`. Define cookie settings, origin validation, and the local request limiter in the same module. Lock the required dependencies with uv. TASK-001 and TASK-002 can run in parallel. | | |
| TASK-003 | After TASK-001 and TASK-002, implement `register_buyer`, `sign_in_with_password`, `create_session`, and `sign_out` in `backend/commerce/accounts/service.py`. Wrap the registration and session writes in a shared transaction. Add `get_current_buyer` using FastAPI's cookie security dependency and the shared SQLAlchemy session. | | |
| TASK-004 | After TASK-003, register the four email and session routes in `backend/commerce/accounts/routes.py` and include the router in `backend/app/main.py`. Wire account-specific no-store and sanitized validation and database errors while preserving the current catalog and search responses. Document cookie authentication and account errors in the public OpenAPI export. Run TEST-001, TEST-002, and TEST-003. | | |

### Implementation Phase 2

- **GOAL-002**: A buyer can link Google and later sign in to the same buyer ID. Tests cover invalid or conflicting identities, unavailable Google, and unchanged account data after verification failures.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-005 | After TASK-004, add Google request schemas, signed challenge helpers, and `verify_google_credential` in `backend/commerce/accounts/google_identity.py`. Use `itsdangerous.URLSafeTimedSerializer` with a dedicated salt to sign the challenge and verify its age. Use `google-auth` with its Requests transport and a five-second timeout for signing-key requests. Provide an injectable verifier for tests. | | |
| TASK-006 | After TASK-005, add `link_google_identity` and `sign_in_with_google` in `service.py` and register the three Google routes in `routes.py`. Verify Google credentials before write transactions. Export the public OpenAPI spec alongside the new routes. Run TEST-004 and TEST-005. | | |

### Implementation Phase 3

- **GOAL-003**: A buyer can complete the account journey in React. The PostgreSQL tests, frontend build, browser checks, and OpenAPI verification pass.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-007 | After TASK-004, add the typed account client in `frontend/src/api/accounts.ts` and the `/register`, `/sign-in`, and `/account` screens in `frontend/src/buyer/BuyerAccount.tsx`. Update `frontend/src/main.tsx` to load the current profile, show the appropriate account links, and keep catalog and search navigation available. Use the existing storefront styles and show accessible form, loading, session-expired, and retry states. | | |
| TASK-008 | After TASK-006 and TASK-007, add `frontend/src/buyer/GoogleSignIn.tsx`. Use the GIS button in popup mode on sign-in and in the account page for linking. Fetch the matching challenge before rendering the button. Send the returned credential to the appropriate same-origin account endpoint and keep it in memory for that exchange only. Update `README.md` with local cookie settings, Google configuration, and commands for running the checks. Run TEST-006 and TEST-007. | | |

## 3. Alternatives

- **ALT-001**: The legacy browser flow pairs a JWT with a refresh token and checks PostgreSQL on protected requests. One revocable cookie backed by the existing `sessions` table provides the required browser sessions and immediate logout with one credential.
- **ALT-002**: The legacy Google flow can provision users or link them during sign-in. Explicit linking follows the returning-buyer requirement and keeps ownership anchored to the current marketplace session.

## 4. Dependencies

- **DEP-001**: Use the existing public FastAPI entry point, SQLAlchemy `Base` and `get_session`, PostgreSQL migration 001, React storefront, and Vite `/api` proxy.
- **DEP-002**: Add `argon2-cffi` and `email-validator` for email and password flows. Add `google-auth[requests]` and `itsdangerous` for Google verification and signed challenges.
- **DEP-003**: Default the allowed storefront origin to `http://127.0.0.1:5173`. Use `EMARKET_APP_ORIGIN` when that address changes. Default `EMARKET_SECURE_COOKIES` to true. Use false only for local HTTP testing.
- **DEP-004**: For live Google checks, set `EMARKET_GOOGLE_CLIENT_ID` and `VITE_GOOGLE_CLIENT_ID` to the same Google Web client ID, register the exact storefront origin, and configure `EMARKET_GOOGLE_CHALLENGE_SECRET` with at least 32 bytes of cryptographically random data on the backend. Use an injected verifier for automated account tests.

## 5. Files

- **FILE-001**: `backend/commerce/accounts/{models,schemas,queries,authentication,service,routes,google_identity}.py` and `backend/app/main.py` hold the account implementation and app wiring.
- **FILE-002**: `frontend/src/api/accounts.ts`, `frontend/src/buyer/BuyerAccount.tsx`, `frontend/src/buyer/GoogleSignIn.tsx`, `frontend/src/main.tsx`, and `frontend/src/storefront.css` hold the storefront journey.
- **FILE-003**: `tests/test_buyer_accounts.py`, `pyproject.toml`, `uv.lock`, `docs/e-market/openapi.yaml`, and `README.md` support setup, verification, and the public contract.

## 6. Testing

- **TEST-001**: Register a buyer with mixed-case email, inspect the normalized database value, verify the stored password hash, and sign in again with the same credentials. Exercise concurrent duplicate registration on separate committed PostgreSQL connections. Verify a failed session insert rolls back the new user and a forged role field is rejected.
- **TEST-002**: Test session expiry, anonymous access, logout, repeated logout, a revoked credential, and two independent browser sessions. Verify each session resolves to its own buyer. Assert the stored token is a digest, the cookie has the required attributes, and catalog and search reads remain public.
- **TEST-003**: Test wrong passwords, unknown users, null password hashes, seeded seller accounts, cross-origin writes, and rate limiting. Verify account validation and dependency errors omit passwords, cookies, and Google credentials. Preserve existing search and catalog error responses.
- **TEST-004**: Register, link a verified Google identity, sign out, sign in through Google, and compare the original buyer ID. Test an unlinked identity with an email matching an existing buyer, conflicting links, a repeated link, and concurrent attempts to link the same Google subject to two buyers. Verify there is one owner.
- **TEST-005**: Simulate invalid Google verification, wrong audience, unverified email, incorrect or expired nonce, wrong challenge purpose, a link challenge issued for another session, and Google downtime. Verify no new session or identity is committed on failure. Use the injected verifier for provider failures and test the actual verifier's claim checks with controlled fixtures.
- **TEST-006**: Build React and exercise registration, returning after a refresh, switching between two buyer accounts, logout, and guest browsing in a standalone headless browser. Exercise Google linking and sign-in with a controlled verifier in the test environment. Record a live provider smoke check when the Google configuration in DEP-004 is available.
- **TEST-007**: Run the backend regression suite against the test database. Separately run `uv run --locked python -m scripts.export_openapi --check` with database and Google connectivity unavailable. Verify all account paths, status codes, and cookie security descriptions appear in the public spec.

## 7. Risks & Assumptions

- **RISK-001**: Google can be unavailable during sign-in. Email and password remain available for the linked buyer, and failed verification leaves the account and identity records intact.
- **RISK-002**: The local rate limiter shares state within one API process. Multiple workers or replicas require a limiter at the shared entry point or shared storage.
- **ASSUMPTION-001**: React and the public API share the storefront origin through the proxy. Each browser session lasts a fixed seven days from issuance.
- **ASSUMPTION-002**: Buyer registration uses email and password. Google first becomes a sign-in method when a buyer links it from their account page. The seeded seller accounts retain their current role and shop assignments.

## 8. Related Specifications / Further Reading

- [System roadmap](feature-system-1.md)
- [Buyer account requirements REQ-01–03](../docs/e-market/Requirements.md)
- [Buyer account specifications SPEC-01–03](../docs/e-market/Specifications.md)
- [Catalog and account migration](../database/migrations/001_catalog.sql)
- [Deferred seller and admin work](../docs/e-market/defer.md)
- [OWASP authentication guidance](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)
- [Google Identity Services integration](https://developers.google.com/identity/gsi/web/guides/integrate)
- [ItsDangerous timestamped signatures](https://itsdangerous.palletsprojects.com/en/stable/timed/)
