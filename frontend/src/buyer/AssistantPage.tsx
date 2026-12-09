import { useState, type FormEvent } from "react";
import { askAssistant, type AssistantReply, type ChatTurn } from "../api/assistant";
import { Icon } from "../icons";
import type { AccountState } from "./BuyerAccount";
import { ProductCard } from "./ProductCard";

type Exchange = { turn: ChatTurn; reply?: AssistantReply };

const EXAMPLES = ["Tôi cần tai nghe bluetooth dưới 500k", "a warm scarf under 300k", "2 hats, 200k in total"];

export function AssistantPage({ account }: { account: AccountState }) {
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string>();

  async function send(text: string) {
    const content = text.trim();
    if (!content || pending) return;
    const history: ChatTurn[] = exchanges.flatMap(({ turn, reply }) =>
      reply ? [turn, { role: "assistant" as const, content: reply.message }] : [turn]).slice(-10);
    const turn: ChatTurn = { role: "user", content: content.slice(0, 1000) };
    setExchanges((current) => [...current, { turn }]);
    setDraft("");
    setPending(true);
    setError(undefined);
    try {
      const reply = await askAssistant([...history, turn]);
      setExchanges((current) => current.map((entry, index) => index === current.length - 1 ? { ...entry, reply } : entry));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The assistant is unavailable.");
      setExchanges((current) => current.slice(0, -1));
      setDraft(content);
    } finally {
      setPending(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void send(draft);
  }

  return (
    <section className="assistant">
      <header className="assistant-hero">
        <span className="assistant-avatar"><Icon name="sparkle" size={26} /></span>
        <div>
          <h1>Shopping assistant</h1>
          <p>Describe what you need and your budget, in Vietnamese or English. Suggestions come only from listings
            that are in stock now, and every reason is taken from the listing itself.</p>
        </div>
      </header>
      {exchanges.length === 0 && (
        <div className="prompt-chips">
          <span className="muted">Try:</span>
          {EXAMPLES.map((example) => (
            <button key={example} type="button" onClick={() => void send(example)}><Icon name="chat" size={14} /> {example}</button>
          ))}
        </div>
      )}
      <ol className="chat-log" aria-live="polite">
        {exchanges.map(({ turn, reply }, index) => (
          <li key={index}>
            <p className="chat-user">{turn.content}</p>
            {reply && (
              <div className="chat-assistant">
                <span className="chat-avatar" aria-hidden="true"><Icon name="sparkle" size={16} /></span>
                <div className="chat-body">
                <p>{reply.message}</p>
                {reply.suggestions.length > 0 && (
                  <ul className="product-grid">
                    {reply.suggestions.map(({ product, reasons }) => (
                      <li key={product.id} className="assistant-suggestion">
                        <ProductCard product={product} account={account} showCartAction />
                        <ul className="reason-list">{reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>
                      </li>
                    ))}
                  </ul>
                )}
                </div>
              </div>
            )}
          </li>
        ))}
      </ol>
      {pending && <p className="typing" role="status"><span /><span /><span /> Thinking…</p>}
      {error && <p className="notice" role="alert">{error}</p>}
      <form className="search-bar assistant-form" onSubmit={submit}>
        <input aria-label="Message" value={draft} maxLength={1000} placeholder="e.g. running shoes under 1 triệu"
          onChange={(event) => setDraft(event.currentTarget.value)} />
        <button type="submit" disabled={pending || !draft.trim()}><Icon name="send" /><span>Send</span></button>
        {exchanges.length > 0 && (
          <button className="account-secondary" type="button" onClick={() => setExchanges([])}>New chat</button>
        )}
      </form>
    </section>
  );
}
