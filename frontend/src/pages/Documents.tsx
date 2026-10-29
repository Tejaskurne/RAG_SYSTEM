import { useCallback, useEffect, useState } from "react";

import { api } from "../api";
import UploadCard from "../components/UploadCard";

type Doc = {
  id: string;
  filename: string;
  status: string;
  created_at: string;
};

export default function Documents() {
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
    <section className="card">
      <h2>Documents</h2>
      <p className="muted">Only you can see these files and the answers from them.</p>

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
  );
}
