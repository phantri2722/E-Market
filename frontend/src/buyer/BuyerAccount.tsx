import { useState, type FormEvent } from "react";
import { changePassword, registerBuyer, signIn, signOut, type BuyerProfile } from "../api/accounts";
import { GoogleSignIn, googleSignInConfigured } from "./GoogleSignIn";

export type AccountPage = "/account" | "/register" | "/sign-in";

export type AccountState =
  | { status: "loading" | "guest" | "error" }
  | { status: "signed_in"; buyer: BuyerProfile };

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "The account request failed. Try again.";
}

function CredentialsForm({ register, onBuyer }: { register: boolean; onBuyer: (buyer: BuyerProfile) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [passwordsMismatch, setPasswordsMismatch] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const values = new FormData(event.currentTarget);
    const credentials = { email: String(values.get("email")), password: String(values.get("password")) };
    setError("");
    if (register && values.get("confirm_password") !== credentials.password) {
      setPasswordsMismatch(true);
      const confirmation = event.currentTarget.elements.namedItem("confirm_password");
      if (confirmation instanceof HTMLInputElement) confirmation.focus();
      return;
    }
    setPasswordsMismatch(false);
    setBusy(true);
    try {
      const buyer = await (register
        ? registerBuyer({ ...credentials, full_name: String(values.get("full_name")) })
        : signIn(credentials));
      onBuyer(buyer);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="account-card">
      <h1>{register ? "Create your account" : "Sign in"}</h1>
      <form className="account-form" onSubmit={submit}>
        {register && <label>Full name<input name="full_name" autoComplete="name" maxLength={100} required /></label>}
        <label>Email<input name="email" inputMode="email" autoCapitalize="none" autoComplete="email" required /></label>
        <label>Password
          <input name="password" type="password"
            autoComplete={register ? "new-password" : "current-password"}
            onChange={register ? () => setPasswordsMismatch(false) : undefined}
            aria-describedby={register ? "password-length" : undefined} required />
        </label>
        {register && <p id="password-length">Use at least 8 characters.</p>}
        {register && (
          <>
            <label>Confirm password
              <input name="confirm_password" type="password" autoComplete="new-password" required
                aria-invalid={passwordsMismatch}
                aria-describedby={passwordsMismatch ? "password-mismatch" : undefined}
                onChange={() => setPasswordsMismatch(false)} />
            </label>
            {passwordsMismatch && <p id="password-mismatch" role="alert">Passwords do not match.</p>}
          </>
        )}
        {error && <p role="alert">{error}</p>}
        <button type="submit" disabled={busy}>{busy ? "Please wait…" : register ? "Create account" : "Sign in"}</button>
      </form>
      {!register && <GoogleSignIn purpose="sign_in" onSuccess={onBuyer} />}
      <p><a href={register ? "/sign-in" : "/register"}>{register ? "Already registered? Sign in" : "Create an account"}</a></p>
    </div>
  );
}

function Profile({ buyer, onBuyer, onLogout }: {
  buyer: BuyerProfile; onBuyer: (buyer: BuyerProfile) => void; onLogout: () => void;
}) {
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [pending, setPending] = useState(false);

  async function updatePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    setPending(true);
    setError("");
    setSuccess("");
    try {
      const updated = await changePassword({
        current_password: String(values.get("current_password")), new_password: String(values.get("new_password")),
      });
      onBuyer(updated);
      form.reset();
      setSuccess("Password changed. Your previous sessions have ended.");
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setPending(false);
    }
  }

  async function logout() {
    setPending(true);
    setError("");
    try {
      await signOut();
      window.google?.accounts.id.disableAutoSelect();
      onLogout();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="account-card">
      <h1>My account</h1>
      <dl><dt>Name</dt><dd>{buyer.full_name}</dd><dt>Email</dt><dd>{buyer.email}</dd></dl>
      <section aria-labelledby="change-password">
        <h2 id="change-password">Change password</h2>
        <form className="account-form" onSubmit={updatePassword}>
          <label>Current password
            <input name="current_password" type="password" autoComplete="current-password" required />
          </label>
          <label>New password
            <input name="new_password" type="password" autoComplete="new-password"
              aria-describedby="new-password-length" required />
          </label>
          <p id="new-password-length">Use at least 8 characters.</p>
          <button type="submit" disabled={pending}>Change password</button>
        </form>
      </section>
      {(buyer.google_linked || googleSignInConfigured) && <section aria-labelledby="linked-google">
        <h2 id="linked-google">Google sign-in</h2>
        {buyer.google_linked ? <p>Google account linked.</p> : <GoogleSignIn purpose="link" onSuccess={onBuyer} />}
      </section>}
      {error && <p role="alert">{error}</p>}
      {success && <p role="status">{success}</p>}
      <button type="button" className="account-secondary" onClick={logout} disabled={pending}>Sign out</button>
    </div>
  );
}

export function BuyerAccount({ page, account, onBuyer, onLogout, retry }: {
  page: AccountPage; account: AccountState; onBuyer: (buyer: BuyerProfile) => void;
  onLogout: () => void; retry: () => void;
}) {
  if (account.status === "signed_in") {
    return <Profile key={account.buyer.id} buyer={account.buyer} onBuyer={onBuyer} onLogout={onLogout} />;
  }
  if (account.status === "loading") return <p role="status">Loading account…</p>;
  if (account.status === "error" && page === "/account") {
    return <div className="notice"><p role="alert">Your account is temporarily unavailable.</p>
      <button onClick={retry}>Try again</button></div>;
  }
  if (page === "/account") {
    return <div className="account-card"><h1>My account</h1><p>Sign in to view your account.</p>
      <a href="/sign-in">Sign in</a></div>;
  }
  return <CredentialsForm register={page === "/register"} onBuyer={onBuyer} />;
}
