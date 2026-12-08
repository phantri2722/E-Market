import type { Product } from "./catalog";

export type ChatTurn = { role: "user" | "assistant"; content: string };
export type AssistantReply = {
  message: string;
  needs_clarification: boolean;
  query: string;
  max_price_vnd: string | null;
  suggestions: { product: Product; reasons: string[] }[];
  interpreter: "rules" | "claude";
};

export async function askAssistant(messages: ChatTurn[]): Promise<AssistantReply> {
  const response = await fetch("/api/v1/assistant/replies", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ messages }),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(typeof error?.detail === "string" ? error.detail
      : response.status === 429 ? "Too many questions. Wait a moment." : "The assistant is unavailable. Try again.");
  }
  return response.json();
}
