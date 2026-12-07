export async function checkApiHealth(signal: AbortSignal): Promise<void> {
  const response = await fetch("/api/health", { signal });

  if (!response.ok) {
    throw new Error("The marketplace API health check failed.");
  }

  const result = await response.json();
  if (result.status !== "ok") {
    throw new Error("The marketplace API returned an unexpected health status.");
  }
}
