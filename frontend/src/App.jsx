import { useEffect, useState } from "react";

export default function App() {
  const [health, setHealth] = useState("Checking...");

  useEffect(() => {
    fetch("/api/health")
      .then((res) => res.json())
      .then((data) => setHealth(JSON.stringify(data)))
      .catch((err) => setHealth(`Error: ${err.message}`));
  }, []);

  return (
    <main style={{ fontFamily: "sans-serif", padding: "2rem" }}>
      <h1>Enterprise Support AI Agent</h1>
      <p>Stage 1 — Step 1: Infrastructure &amp; Health Check</p>
      <p>
        <strong>Backend Health (/api/health):</strong> {health}
      </p>
    </main>
  );
}
