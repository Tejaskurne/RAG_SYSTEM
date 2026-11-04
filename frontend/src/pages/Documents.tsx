import { useCallback, useEffect, useState } from "react";
import { useOutletContext } from "react-router-dom";

import { api } from "../api";
import UploadCard from "../components/UploadCard";
import type { ShellContext } from "../types";

type Doc = {
  id: string;
  filename: string;
  status: string;
  created_at: string;
};

export default function Documents() {
  const { openSidebar } = useOutletContext<ShellContext>();
  const [docs, setDocs] = useState<Doc[] | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setDocs(await api.get<Doc[]>("/api/documents"));
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load documents");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const pending =
    docs?.some((doc) => doc.status === "queued" || doc.status === "running") ??
    false;

  useEffect(() => {
    if (!pending) return;
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [pending, load]);

  async function remove(doc: Doc) {
    if (!window.confirm(`Delete ${doc.filename}? Its chunks are removed too.`)) return;
    try {
      await api.del(`/api/documents/${doc.id}`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete the document");
    }
  }

  return (
    <div className="page">
      <header className="page-header">
        <button
          className="menu-button"
          onClick={openSidebar}
          aria-label="Open sidebar"
        >
          ☰
        </button>
        <h1 className="page-title">Documents</h1>
      </header>

      <div className="page-scroll">
        <div className="page-inner">
          <section className="card">
            <h2>Your documents</h2>
            <p className="muted">
              Only you can see these files and the answers from them.
            </p>

            <UploadCard onFinished={load} />

            {error && <p className="error">{error}</p>}

            {docs === null ? (
              <p className="muted">Loading…</p>
            ) : docs.length === 0 ? (
              <p className="muted">No documents yet.</p>
            ) : (
              <ul className="rows">
                {docs.map((doc) => (
                  <li key={doc.id}>
                    <span>{doc.filename}</span>
                    <span className={`badge ${doc.status}`}>{doc.status}</span>
                    <button className="link danger" onClick={() => remove(doc)}>
                      Delete
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
