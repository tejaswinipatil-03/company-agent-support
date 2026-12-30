import { useEffect, useState } from "react";
import { listDocuments, uploadDocument } from "../api";

const ALL_ROLES = ["employee", "approver", "admin"];

export default function UploadPage() {
  const [file, setFile] = useState(null);
  const [selectedRoles, setSelectedRoles] = useState(["employee"]);
  const [uploading, setUploading] = useState(false);
  const [loadingDocs, setLoadingDocs] = useState(true);
  const [documents, setDocuments] = useState([]);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function fetchDocs() {
    setLoadingDocs(true);
    setError("");
    try {
      const data = await listDocuments();
      setDocuments(data);
    } catch (err) {
      setError(err.message || "Failed to load documents");
    } finally {
      setLoadingDocs(false);
    }
  }

  useEffect(() => {
    fetchDocs();
  }, []);

  function toggleRole(role) {
    setSelectedRoles((prev) =>
      prev.includes(role) ? prev.filter((r) => r !== role) : [...prev, role]
    );
  }

  async function handleUpload(e) {
    e.preventDefault();
    setError("");
    setSuccess("");

    if (!file) {
      setError("Please select a PDF file.");
      return;
    }
    if (selectedRoles.length === 0) {
      setError("Please select at least one allowed role.");
      return;
    }

    setUploading(true);
    try {
      const created = await uploadDocument(file, selectedRoles);
      setSuccess(
        `Uploaded "${created.filename}" (${created.page_count} pages, ${created.chunk_count} chunks).`
      );
      setFile(null);
      e.target.reset();
      await fetchDocs();
    } catch (err) {
      setError(err.message || "Upload failed");
    } finally {
      setUploading(false);
    }
  }

  return (
    <div className="stack-lg">
      <section className="card">
        <h2>Upload PDF Document</h2>
        <p className="subtitle">
          Only text-based PDFs are supported. Select which roles can view answers from this file.
        </p>

        {error && <div className="alert error">{error}</div>}
        {success && <div className="alert success">{success}</div>}

        <form onSubmit={handleUpload} className="stack">
          <label className="field">
            <span>PDF File</span>
            <input
              type="file"
              accept=".pdf,application/pdf"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
              disabled={uploading}
            />
          </label>

          <div className="field">
            <span>Allowed Roles</span>
            <div className="checkbox-row">
              {ALL_ROLES.map((role) => (
                <label key={role} className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={selectedRoles.includes(role)}
                    onChange={() => toggleRole(role)}
                    disabled={uploading}
                  />
                  <span>{role}</span>
                </label>
              ))}
            </div>
          </div>

          <button type="submit" className="btn primary" disabled={uploading}>
            {uploading ? "Uploading & Indexing..." : "Upload PDF"}
          </button>
        </form>
      </section>

      <section className="card">
        <h2>Uploaded Documents</h2>
        {loadingDocs ? (
          <p className="muted">Loading documents...</p>
        ) : documents.length === 0 ? (
          <p className="muted">No documents uploaded yet.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>File Name</th>
                  <th>Pages</th>
                  <th>Chunks</th>
                  <th>Allowed Roles</th>
                </tr>
              </thead>
              <tbody>
                {documents.map((doc) => (
                  <tr key={doc.id}>
                    <td>{doc.filename}</td>
                    <td>{doc.page_count}</td>
                    <td>{doc.chunk_count}</td>
                    <td>{doc.allowed_roles.join(", ")}</td>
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
