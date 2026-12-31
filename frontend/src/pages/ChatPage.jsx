import { useState } from "react";
import { askQuestion, cancelAction, confirmAction } from "../api";

export default function ChatPage() {
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
  const [actionBusyId, setActionBusyId] = useState(null);
  const [error, setError] = useState("");

  async function handleAsk(e) {
    e.preventDefault();
    const trimmed = question.trim();
    if (!trimmed) return;

    setError("");
    setLoading(true);
    try {
      const data = await askQuestion(trimmed);
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          question: trimmed,
          answer: data.answer,
          sources: data.sources || [],
          pending_action: data.pending_action || null,
          action_status: null,
          action_message: "",
        },
      ]);
      setQuestion("");
    } catch (err) {
      setError(err.message || "Failed to get an answer");
    } finally {
      setLoading(false);
    }
  }

  async function handleDecision(msgId, actionId, isConfirm) {
    setError("");
    setActionBusyId(actionId);
    try {
      const res = isConfirm ? await confirmAction(actionId) : await cancelAction(actionId);
      setMessages((prev) =>
        prev.map((m) =>
          m.id === msgId
            ? {
                ...m,
                action_status: isConfirm ? "confirmed" : "cancelled",
                action_message: res.message,
              }
            : m
        )
      );
    } catch (err) {
      setError(err.message || "Action failed");
    } finally {
      setActionBusyId(null);
    }
  }

  return (
    <div className="stack-lg">
      <section className="card">
        <h2>Company Support Assistant</h2>
        <p className="subtitle">
          Ask policy questions, raise support tickets, or request leave.
        </p>

        {error && <div className="alert error">{error}</div>}

        <form onSubmit={handleAsk} className="chat-form">
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask a question, report an issue, or request leave..."
            disabled={loading}
          />
          <button type="submit" className="btn primary" disabled={loading || !question.trim()}>
            {loading ? "Thinking..." : "Send"}
          </button>
        </form>
      </section>

      <section className="stack">
        {messages.length === 0 ? (
          <div className="card muted">No messages yet.</div>
        ) : (
          messages.map((msg) => (
            <div key={msg.id} className="card message-card">
              <div className="question-text">You: {msg.question}</div>
              <div className="answer-text">{msg.answer}</div>

              {msg.pending_action && (
                <div className="confirm-box">
                  <div className="confirm-title">{msg.pending_action.summary}</div>
                  {msg.pending_action.action_type === "create_leave" && (
                    <div className="confirm-details">
                      Dates: {msg.pending_action.details.start_date} to{" "}
                      {msg.pending_action.details.end_date} (
                      {msg.pending_action.details.days_requested} weekday(s)) | Reason:{" "}
                      {msg.pending_action.details.reason}
                    </div>
                  )}
                  {msg.pending_action.action_type === "create_ticket" && (
                    <div className="confirm-details">
                      Category: {msg.pending_action.details.category} | Description:{" "}
                      {msg.pending_action.details.description}
                    </div>
                  )}

                  {msg.action_status ? (
                    <div className="alert success" style={{ marginTop: "0.5rem", marginBottom: 0 }}>
                      {msg.action_message}
                    </div>
                  ) : (
                    <div className="confirm-actions">
                      <button
                        type="button"
                        className="btn primary"
                        disabled={actionBusyId === msg.pending_action.action_id}
                        onClick={() =>
                          handleDecision(msg.id, msg.pending_action.action_id, true)
                        }
                      >
                        Confirm
                      </button>
                      <button
                        type="button"
                        className="btn secondary"
                        disabled={actionBusyId === msg.pending_action.action_id}
                        onClick={() =>
                          handleDecision(msg.id, msg.pending_action.action_id, false)
                        }
                      >
                        Cancel
                      </button>
                    </div>
                  )}
                </div>
              )}

              {msg.sources.length > 0 && (
                <div className="sources-box">
                  <strong>Sources:</strong>
                  <ul>
                    {msg.sources.map((src, idx) => (
                      <li key={`${src.document_name}-${src.page}-${idx}`}>
                        {src.document_name} (page {src.page})
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          ))
        )}
      </section>
    </div>
  );
}
