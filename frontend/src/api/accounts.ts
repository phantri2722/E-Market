export type UserRole = "buyer" | "seller" | "admin";

export type BuyerProfile = {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  google_linked: boolean;
};

type BuyerSession = {
  access_token: string;
  token_type: "Bearer";
  expires_in: number;
  user: BuyerProfile;
};

export type GooglePurpose = "sign_in" | "link";

export class AccountRequestError extends Error {
  constructor(readonly status: number, message: string, readonly body?: unknown) {
    super(message);
  }
}

let accessToken: string | undefined;
let accessExpiresAt = 0;
let activeBuyerId: string | undefined;
let refreshedSession: Promise<BuyerProfile | null> | undefined;

async function withSessionLock<T>(operation: () => Promise<T>): Promise<T> {
  return navigator.locks ? await navigator.locks.request("emarket-account-session", operation) : operation();
}

async function request<T>(
  path: string, method = "GET", body?: object, bearer?: string, keepalive = false, extra?: Record<string, string>,
  onHeaders?: (headers: Headers) => void,
): Promise<T> {
  const headers = new Headers(extra);
  if (body) headers.set("Content-Type", "application/json");
  if (bearer) headers.set("Authorization", `Bearer ${bearer}`);
  const response = await fetch(`/api/v1${path}`, {
    method, headers, body: body && JSON.stringify(body), credentials: "same-origin", keepalive,
  });
  onHeaders?.(response.headers);
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new AccountRequestError(
      response.status,
      typeof error?.detail === "string" ? error.detail : "The request failed. Try again.",
      error,
    );
  }
  return response.status === 204 ? undefined as T : response.json();
}

function acceptSession(session: BuyerSession): BuyerProfile {
  accessToken = session.access_token;
  accessExpiresAt = Date.now() + session.expires_in * 1000;
  activeBuyerId = session.user.id;
  return session.user;
}

function clearSession() {
  accessToken = undefined;
  accessExpiresAt = 0;
  activeBuyerId = undefined;
}

async function refreshFromCookie() {
  try {
    return acceptSession(await request<BuyerSession>("/auth/tokens", "POST"));
  } catch (error) {
    if (!(error instanceof AccountRequestError) || error.status !== 401) throw error;
    clearSession();
    return null;
  }
}

export function restoreSession(): Promise<BuyerProfile | null> {
  if (!refreshedSession) {
    refreshedSession = withSessionLock(refreshFromCookie).finally(() => { refreshedSession = undefined; });
  }
  return refreshedSession;
}

async function freshBuyerToken(recheckCookie = false): Promise<string> {
  const expectedBuyer = activeBuyerId;
  if (!recheckCookie && expectedBuyer && accessToken && accessExpiresAt - Date.now() > 5000) return accessToken;
  if (expectedBuyer) {
    const buyer = await refreshFromCookie();
    if (buyer?.id === expectedBuyer && accessToken) return accessToken;
    clearSession();
  }
  throw new AccountRequestError(401, "Your session has ended or changed. Reload the page to continue.");
}

export async function getBuyerProfile(): Promise<BuyerProfile | null> {
  if (!accessToken) return restoreSession();
  try {
    return await request<BuyerProfile>("/users/me", "GET", undefined, accessToken);
  } catch (error) {
    if (!(error instanceof AccountRequestError) || error.status !== 401) throw error;
  }
  const buyer = await restoreSession();
  return buyer && accessToken ? request<BuyerProfile>("/users/me", "GET", undefined, accessToken) : null;
}

export function requestForBuyer<T>(buyerId: string, path: string, method = "GET", body?: object) {
  return withSessionLock(async () => {
    if (activeBuyerId !== buyerId) {
      throw new AccountRequestError(401, "Your session has ended or changed. Reload the page to continue.");
    }
    return request<T>(path, method, body, await freshBuyerToken(method !== "GET"));
  });
}

/** Authenticated request for any role that also returns the ETag (optimistic concurrency). */
export function requestWithEtag<T>(userId: string, path: string, method = "GET", body?: object, ifMatch?: string) {
  return withSessionLock(async () => {
    if (activeBuyerId !== userId) {
      throw new AccountRequestError(401, "Your session has ended or changed. Reload the page to continue.");
    }
    let etag: string | null = null;
    const data = await request<T>(path, method, body, await freshBuyerToken(method !== "GET"), false,
      ifMatch ? { "If-Match": ifMatch } : undefined, (headers) => { etag = headers.get("ETag"); });
    return { data, etag: etag as string | null };
  });
}

export async function postBuyerActivity(buyerId: string, path: string, body?: object): Promise<void> {
  if (activeBuyerId === buyerId && accessToken && Date.now() < accessExpiresAt) {
    await request<void>(path, "POST", body, accessToken, true);
  }
}

export function registerBuyer(input: { email: string; full_name: string; password: string }) {
  return withSessionLock(async () => acceptSession(await request<BuyerSession>("/users", "POST", input)));
}

export function signIn(input: { email: string; password: string }) {
  return withSessionLock(async () => acceptSession(await request<BuyerSession>("/auth/sessions", "POST", input)));
}

export function signOut() {
  return withSessionLock(async () => {
    const expectedBuyer = activeBuyerId;
    const buyer = await refreshFromCookie();
    if (buyer && buyer.id !== expectedBuyer) {
      clearSession();
      throw new AccountRequestError(409, "Your account changed in another tab. Reload the page to continue.");
    }
    await request<void>("/auth/sessions/current", "DELETE");
    clearSession();
  });
}

export function changePassword(input: { current_password: string; new_password: string }) {
  return withSessionLock(async () =>
    acceptSession(await request<BuyerSession>("/users/me/password", "PUT", input, await freshBuyerToken(true))));
}

export function startGoogleChallenge(purpose: GooglePurpose) {
  if (purpose === "link") {
    return withSessionLock(async () =>
      request<{ nonce: string }>("/auth/google-challenge", "POST", { purpose }, await freshBuyerToken()));
  }
  return request<{ nonce: string }>("/auth/google-challenge", "POST", { purpose });
}

export function submitGoogleCredential(purpose: GooglePurpose, credential: string) {
  if (purpose === "link") {
    return withSessionLock(async () =>
      request<BuyerProfile>("/users/me/identities/google", "POST", { credential }, await freshBuyerToken()));
  }
  return withSessionLock(async () =>
    acceptSession(await request<BuyerSession>("/auth/sessions/google", "POST", { credential })));
}
