import { useEffect, useState } from "react";
import { clearToken, getMe, getToken, logout, setUnauthorizedHandler } from "./api";
import ApprovalsPage from "./pages/ApprovalsPage";
import ChatPage from "./pages/ChatPage";
import LoginPage from "./pages/LoginPage";
import MyRequestsPage from "./pages/MyRequestsPage";
import UploadPage from "./pages/UploadPage";

export default function App() {
  const [user, setUser] = useState(null);
  const [checkingSession, setCheckingSession] = useState(true);
  const [activeTab, setActiveTab] = useState("chat");
  const [authMessage, setAuthMessage] = useState("");

  useEffect(() => {
    setUnauthorizedHandler((msg) => {
      setUser(null);
      setActiveTab("chat");
      setAuthMessage(msg || "Session expired. Please log in again.");
    });

    const token = getToken();
    if (!token) {
      setCheckingSession(false);
      return;
    }

    getMe()
      .then((me) => setUser(me))
      .catch(() => {
        clearToken();
        setUser(null);
      })
      .finally(() => setCheckingSession(false));
  }, []);

  async function handleLogout() {
    await logout();
    setUser(null);
    setActiveTab("chat");
    setAuthMessage("");
  }

  if (checkingSession) {
    return (
      <div className="auth-container">
        <div className="card">Checking session...</div>
      </div>
    );
  }

  if (!user) {
    return (
      <LoginPage
        initialMessage={authMessage}
        onLoginSuccess={(loggedInUser) => {
          setAuthMessage("");
          setUser(loggedInUser);
          setActiveTab("chat");
        }}
      />
    );
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-left">
          <span className="brand">Enterprise Support AI</span>
          <nav className="nav-tabs">
            <button
              type="button"
              className={`nav-btn ${activeTab === "chat" ? "active" : ""}`}
              onClick={() => setActiveTab("chat")}
            >
              Chat
            </button>
            <button
              type="button"
              className={`nav-btn ${activeTab === "requests" ? "active" : ""}`}
              onClick={() => setActiveTab("requests")}
            >
              My Tickets &amp; Leave
            </button>
            {user.role === "approver" && (
              <button
                type="button"
                className={`nav-btn ${activeTab === "approvals" ? "active" : ""}`}
                onClick={() => setActiveTab("approvals")}
              >
                Approvals
              </button>
            )}
            {user.role === "admin" && (
              <button
                type="button"
                className={`nav-btn ${activeTab === "upload" ? "active" : ""}`}
                onClick={() => setActiveTab("upload")}
              >
                Upload PDFs
              </button>
            )}
          </nav>
        </div>

        <div className="topbar-right">
          <span className="user-badge">
            {user.email} ({user.role})
          </span>
          <button type="button" className="btn secondary" onClick={handleLogout}>
            Logout
          </button>
        </div>
      </header>

      <main className="main-content">
        {activeTab === "upload" && user.role === "admin" ? (
          <UploadPage />
        ) : activeTab === "approvals" && user.role === "approver" ? (
          <ApprovalsPage />
        ) : activeTab === "requests" ? (
          <MyRequestsPage />
        ) : (
          <ChatPage />
        )}
      </main>
    </div>
  );
}
