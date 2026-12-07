import { useEffect, useState } from "react";
import { checkApiHealth } from "../api/health";

export function Storefront() {
  const [status, setStatus] = useState("Connecting to the marketplace…");

  useEffect(() => {
    const controller = new AbortController();

    checkApiHealth(controller.signal).then(
      () => setStatus("Marketplace API connected."),
      () => {
        if (!controller.signal.aborted) {
          setStatus("The marketplace API is unavailable.");
        }
      },
    );

    return () => controller.abort();
  }, []);

  return (
    <main>
      <h1>E-Market</h1>
      <p role="status">{status}</p>
    </main>
  );
}
