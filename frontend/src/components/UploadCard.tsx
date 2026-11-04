import { useEffect, useRef, useState, type ChangeEvent } from "react";

import { api } from "../api";

type Upload = {
  key: string;
  name: string;
  status: string;
  error?: string;
};

type Job = { status: string; error: string | null };

const POLL_MS = 1500;
const MAX_POLLS = 80; // ~2 minutes

export default function UploadCard({ onFinished }: { onFinished: () => void }) {
  const [uploads, setUploads] = useState<Upload[]>([]);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  function update(key: string, patch: Partial<Upload>) {
    setUploads((prev) =>
      prev.map((upload) => (upload.key === key ? { ...upload, ...patch } : upload)),
    );
  }

  async function poll(key: string, jobId: string) {
    for (let attempt = 0; attempt < MAX_POLLS; attempt++) {
      try {
        const job = await api.get<Job>(`/api/ingest/jobs/${jobId}`);
        update(key, { status: job.status, error: job.error ?? undefined });
        if (job.status === "done" || job.status === "failed") {
          onFinished();
          return;
        }
      } catch (err) {
        update(key, {
          status: "failed",
          error: err instanceof Error ? err.message : "Lost track of the job",
        });
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, POLL_MS));
      if (!alive.current) return;
    }
    update(key, {
      status: "queued",
      error: "Still queued. Check that the worker is running.",
    });
  }

  async function handleFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = event.target.files;
    if (!files || files.length === 0) return;

    for (const file of Array.from(files)) {
      const key = `${Date.now()}-${file.name}`;
      setUploads((prev) => [{ key, name: file.name, status: "uploading" }, ...prev]);

      const form = new FormData();
      form.append("file", file);
      try {
        const result = await api.postForm<{ job_id: string; document_id: string }>(
          "/api/ingest/upload",
          form,
        );
        update(key, { status: "queued" });
        onFinished();
        void poll(key, result.job_id);
      } catch (err) {
        update(key, {
          status: "failed",
          error: err instanceof Error ? err.message : "Upload failed",
        });
      }
    }

    event.target.value = "";
  }

  return (
    <div className="upload">
      <label className="file-picker">
        <span>Upload PDF, DOCX or TXT</span>
        <input
          type="file"
          accept=".pdf,.docx,.txt"
          multiple
          onChange={handleFiles}
        />
      </label>

      {uploads.length > 0 && (
        <ul className="rows">
          {uploads.map((upload) => (
            <li key={upload.key}>
              <span>{upload.name}</span>
              <span className={`badge ${upload.status}`}>{upload.status}</span>
              {upload.error && <span className="error">{upload.error}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
