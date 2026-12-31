import { useEffect, useState } from "react";
import { decideApproval, getPendingApprovals } from "../api";

export default function ApprovalsPage() {
  const [items, setItems] = useState([]);
  const [notes, setNotes] = useState({});
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState(null);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function loadPending() {
    setLoading(true);
    setError("");
    try {
      setItems(await getPendingApprovals());
    } catch (err) {
      setError(err.message || "Failed to load pending approvals");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadPending();
  }, []);

  async function handleDecide(requestId, decision) {
    setError("");
    setSuccess("");
    setBusyId(requestId);
    try {
      const res = await decideApproval(requestId, decision, notes[requestId] || "");
      setSuccess(`Leave request #${res.id} marked ${res.status}.`);
      await loadPending();
    } catch (err) {
      setError(err.message || "Failed to submit decision");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="card">
      <h2>Pending Leave Approvals</h2>
      <p className="subtitle">Review leave requests submitted by other users.</p>

      {error && <div className="alert error">{error}</div>}
      {success && <div className="alert success">{success}</div>}

      {loading ? (
        <p className="muted">Loading pending requests...</p>
      ) : items.length === 0 ? (
        <p className="muted">No pending requests to review.</p>
      ) : (
        <div className="stack">
          {items.map((item) => (
            <div key={item.id} className="confirm-box">
              <div className="confirm-title">
                #{item.id} — {item.user_name} ({item.user_email})
              </div>
              <div className="confirm-details">
                Dates: {item.start_date} to {item.end_date} ({item.days_requested} weekday(s)) |
                Reason: {item.reason}
              </div>
              <div className="chat-form" style={{ marginTop: "0.5rem" }}>
                <input
                  type="text"
                  placeholder="Optional decision note..."
                  value={notes[item.id] || ""}
                  onChange={(e) => setNotes((prev) => ({ ...prev, [item.id]: e.target.value }))}
                  disabled={busyId === item.id}
                />
                <button
                  type="button"
                  className="btn primary"
                  disabled={busyId === item.id}
                  onClick={() => handleDecide(item.id, "approved")}
                >
                  Approve
                </button>
                <button
                  type="button"
                  className="btn secondary"
                  disabled={busyId === item.id}
                  onClick={() => handleDecide(item.id, "rejected")}
                >
                  Reject
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
