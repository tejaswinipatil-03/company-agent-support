import { useEffect, useState } from "react";
import { getMyLeave, getMyTickets } from "../api";

export default function MyRequestsPage() {
  const [tickets, setTickets] = useState([]);
  const [leave, setLeave] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  async function loadData() {
    setLoading(true);
    setError("");
    try {
      const [t, l] = await Promise.all([getMyTickets(), getMyLeave()]);
      setTickets(t);
      setLeave(l);
    } catch (err) {
      setError(err.message || "Failed to load tickets and leave");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadData();
  }, []);

  if (loading) {
    return <div className="card muted">Loading your tickets and leave...</div>;
  }

  return (
    <div className="stack-lg">
      {error && <div className="alert error">{error}</div>}

      <section className="card">
        <h2>My Leave Balance &amp; Requests</h2>
        {leave && (
          <p className="subtitle">
            Remaining: <strong>{leave.annual_days_remaining}</strong> day(s) | Pending:{" "}
            <strong>{leave.pending_days}</strong> day(s) | Available:{" "}
            <strong>{leave.available_days}</strong> day(s)
          </p>
        )}

        {!leave || leave.requests.length === 0 ? (
          <p className="muted">No leave requests yet.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Dates</th>
                  <th>Weekdays</th>
                  <th>Reason</th>
                  <th>Status</th>
                  <th>Note</th>
                </tr>
              </thead>
              <tbody>
                {leave.requests.map((r) => (
                  <tr key={r.id}>
                    <td>#{r.id}</td>
                    <td>
                      {r.start_date} to {r.end_date}
                    </td>
                    <td>{r.days_requested}</td>
                    <td>{r.reason}</td>
                    <td>{r.status}</td>
                    <td>{r.decision_note || "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="card">
        <h2>My Support Tickets</h2>
        {tickets.length === 0 ? (
          <p className="muted">No tickets raised yet.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Title</th>
                  <th>Category</th>
                  <th>Status</th>
                  <th>Description</th>
                </tr>
              </thead>
              <tbody>
                {tickets.map((t) => (
                  <tr key={t.id}>
                    <td>#{t.id}</td>
                    <td>{t.title}</td>
                    <td>{t.category}</td>
                    <td>{t.status}</td>
                    <td>{t.description}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
