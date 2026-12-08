import { useEffect, useRef, useState } from "react";
import { startGoogleChallenge, submitGoogleCredential, type BuyerProfile, type GooglePurpose } from "../api/accounts";

type GoogleIdentity = {
  initialize(options: {
    client_id: string;
    nonce: string;
    callback: (response: { credential: string }) => void;
  }): void;
  renderButton(element: HTMLElement, options: { text: "signin_with" | "continue_with"; theme: "outline" }): void;
  disableAutoSelect(): void;
};

declare global {
  interface Window {
    google?: { accounts: { id: GoogleIdentity } };
  }
}

const CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID as string | undefined;
export const googleSignInConfigured = Boolean(CLIENT_ID?.trim());
let googleScript: Promise<GoogleIdentity> | undefined;

function loadGoogle(): Promise<GoogleIdentity> {
  const loaded = window.google?.accounts.id;
  if (loaded) return Promise.resolve(loaded);
  googleScript ??= new Promise<GoogleIdentity>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "https://accounts.google.com/gsi/client";
    script.async = true;
    function fail() {
      window.clearTimeout(timer);
      script.remove();
      reject(new Error("Google sign-in is temporarily unavailable. Try again."));
    }
    const timer = window.setTimeout(fail, 10000);
    script.onload = () => {
      const identity = window.google?.accounts.id;
      window.clearTimeout(timer);
      if (identity) resolve(identity);
      else fail();
    };
    script.onerror = fail;
    document.head.append(script);
  }).catch((error) => {
    googleScript = undefined;
    throw error;
  });
  return googleScript;
}

export function GoogleSignIn({ purpose, onSuccess }: {
  purpose: GooglePurpose;
  onSuccess: (buyer: BuyerProfile) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const onResult = useRef(onSuccess);
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  onResult.current = onSuccess;

  useEffect(() => {
    if (!CLIENT_ID || !attempt || !container.current) return;
    const clientId = CLIENT_ID;
    const target = container.current;
    let active = true;
    loadGoogle().then(async (google) => {
      if (!active) return;
      const { nonce } = await startGoogleChallenge(purpose);
      if (!active) return;
      google.initialize({
        client_id: clientId, nonce,
        callback: ({ credential }) => {
          if (!active) return;
          setBusy(true);
          target.replaceChildren();
          void submitGoogleCredential(purpose, credential)
            .then((buyer) => { if (active) onResult.current(buyer); })
            .catch((failure: unknown) => {
              if (active) setError(failure instanceof Error ? failure.message : "Google sign-in failed.");
            })
            .finally(() => { if (active) setBusy(false); });
        },
      });
      google.renderButton(target, { text: purpose === "link" ? "continue_with" : "signin_with", theme: "outline" });
      setBusy(false);
    }).catch((failure: unknown) => {
      if (!active) return;
      setError(failure instanceof Error ? failure.message : "Google sign-in failed.");
      setBusy(false);
    });
    return () => {
      active = false;
      target.replaceChildren();
    };
  }, [attempt, purpose]);

  if (!googleSignInConfigured) return null;
  return (
    <div className="account-google">
      {error && <p role="alert">{error}</p>}
      {busy && <p role="status">Connecting to Google…</p>}
      {(!attempt || error) && (
        <button type="button" className="account-secondary" disabled={busy} onClick={() => {
          setBusy(true);
          setError("");
          setAttempt((count) => count + 1);
        }}>
          {error ? "Try Google again" : purpose === "link" ? "Link Google account" : "Use Google"}
        </button>
      )}
      <div ref={container} />
    </div>
  );
}
