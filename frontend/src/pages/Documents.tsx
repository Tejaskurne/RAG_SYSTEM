import { useCallback, useEffect, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";

import { api } from "../api";
import UploadCard from "../components/UploadCard";
import type { ShellContext } from "../types";

type Doc = {
  id: string;
  filename: string;
  status: string;
  error?: string | null;
  created_at: string;
};

const PAGE = 200;

export default function Documents() {
  const { openSidebar } = useOutletContext<ShellContext>();
  const [docs, setDocs] = useState<Doc[] | null>(null);
  const [limit, setLimit] = useState(PAGE);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setDocs(await api.get<Doc[]>(`/api/documents?limit=${limit}`));
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load documents");
    }
  }, [limit]);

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

  async function retry(doc: Doc) {
    try {
      await api.post(`/api/documents/${doc.id}/retry`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not retry the document");
    }
  }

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
      <header className="page-header docs-header">
        <button
          className="menu-button"
          onClick={openSidebar}
          aria-label="Open sidebar"
        >
          ☰
        </button>
      </header>

      <div className="page-scroll">
        <div className="docs-inner">
          <h1 className="docs-title">Your documents</h1>
          <p className="docs-subtitle">
            Only you can see these files and the answers from them.
          </p>

          <UploadCard onFinished={load} />

          <nav className="pipeline" aria-label="How it works">
            <span className="pipeline-step">Upload</span>
            <span className="pipeline-line" aria-hidden="true" />
            <span className="pipeline-step">Split into passages</span>
            <span className="pipeline-line" aria-hidden="true" />
            <span className="pipeline-step">Embed</span>
            <span className="pipeline-line" aria-hidden="true" />
            <Link to="/chat" className="pipeline-step active">
              Ask questions
            </Link>
          </nav>

          {error && <p className="error">{error}</p>}

          <section className="library">
            <h2 className="library-title">Library</h2>
            {docs === null ? (
              <p className="library-empty">Loading…</p>
            ) : docs.length === 0 ? (
              <p className="library-empty">No documents yet.</p>
            ) : (
              <ul className="rows">
                {docs.map((doc) => (
                  <li key={doc.id}>
                    <span>{doc.filename}</span>
                    {doc.error && <span className="doc-error">{doc.error}</span>}
                    <span className={`badge ${doc.status}`}>{doc.status}</span>
                    {doc.status === "failed" && (
                      <button className="link" onClick={() => retry(doc)}>
                        Retry
                      </button>
                    )}
                    <button className="link danger" onClick={() => remove(doc)}>
                      Delete
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {docs !== null && docs.length === limit && (
              <button
                className="link show-more"
                onClick={() => setLimit(limit + PAGE)}
              >
                Show more
              </button>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
