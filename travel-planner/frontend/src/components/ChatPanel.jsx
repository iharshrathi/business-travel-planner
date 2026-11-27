import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { AGENT_NAMES } from "../utils";

const SUGGESTIONS = [
  "Reduce the budget by 10%",
  "Add Paris",
  "Make it 3 travellers",
  "Replace the Tower of London with Borough Market",
  "Why did you choose this hotel?",
  "Book this trip",
];

export default function ChatPanel({ tripId, onTripUpdate, onApprovalCreated, readOnly }) {
  const [messages, setMessages] = useState([]);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const end = useRef(null);

  useEffect(() => {
    api.messages(tripId).then((rows) => setMessages(rows.map((m) => ({ role: m.role, content: m.content, ran: m.meta?.agents_rerun })))).catch(() => {});
  }, [tripId]);
  useEffect(() => { end.current?.scrollIntoView?.({ behavior: "smooth" }); }, [messages, sending]);

  async function send(message) {
    const clean = message.trim();
    if (!clean || sending) return;
    setError("");
    setText("");
    setSending(true);
    setMessages((m) => [...m, { role: "user", content: clean }]);
    try {
      const result = await api.chat(tripId, clean);
      setMessages((m) => [...m, { role: "assistant", content: result.reply, ran: result.agents_rerun }]);
      if (result.replanned) onTripUpdate(result.trip);
      if (result.approval_id) onApprovalCreated?.();
    } catch (e) {
      setError(e.message);
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="card chat">
      <div className="chat-head">
        <h3>Travel assistant</h3>
        <div className="muted">Ask for changes in plain English. I update this trip instead of starting over.</div>
      </div>
      <div className="chat-log" aria-live="polite">
        {messages.length === 0 && (
          <div className="bubble assistant">Hello! Tell me what to change: budget, dates, travellers, cities or attractions. You can also ask about policy or local tips.</div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`bubble ${m.role}`}>
            {m.content}
            {m.ran?.length > 0 && <div className="muted" style={{ marginTop: 4 }}>Re-ran: {m.ran.map((a) => AGENT_NAMES[a] || a).join(" → ")}</div>}
          </div>
        ))}
        {sending && <div className="bubble assistant">Working on it…</div>}
        <div ref={end} />
      </div>
      <div className="chat-foot">
        {readOnly && <div className="notice">You are viewing an older version. Return to the latest version to make changes.</div>}
        <div className="chips">
          {SUGGESTIONS.map((s) => <button key={s} className="chip" disabled={sending || readOnly} onClick={() => send(s)}>{s}</button>)}
        </div>
        {error && <div className="error">{error}</div>}
        <form onSubmit={(e) => { e.preventDefault(); send(text); }} className="row" style={{ flexWrap: "nowrap" }}>
          <input aria-label="Message" value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. cut the budget by 15%" disabled={sending || readOnly} />
          <button className="btn" disabled={sending || readOnly || !text.trim()}>Send</button>
        </form>
      </div>
    </div>
  );
}
