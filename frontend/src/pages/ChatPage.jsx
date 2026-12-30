import { useState } from "react";
import { askQuestion } from "../api";

export default function ChatPage() {
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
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
        },
      ]);
      setQuestion("");
    } catch (err) {
      setError(err.message || "Failed to get an answer");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="stack-lg">
      <section className="card">
        <h2>Ask Company Support</h2>
        <p className="subtitle">
          Answers are generated only from documents your role is permitted to view.
        </p>

        {error && <div className="alert error">{error}</div>}

        <form onSubmit={handleAsk} className="chat-form">
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask a question about company policies..."
            disabled={loading}
          />
          <button type="submit" className="btn primary" disabled={loading || !question.trim()}>
            {loading ? "Searching..." : "Ask"}
          </button>
        </form>
      </section>

      <section className="stack">
        {messages.length === 0 ? (
          <div className="card muted">No questions asked yet.</div>
        ) : (
          messages.map((msg) => (
            <div key={msg.id} className="card message-card">
              <div className="question-text">Q: {msg.question}</div>
              <div className="answer-text">{msg.answer}</div>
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
