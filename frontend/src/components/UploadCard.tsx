import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type DragEvent,
} from "react";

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

function FileUpIcon() {
  return (
    <svg
      width="38"
      height="38"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8z" />
      <path d="M14 3v5h5" />
      <path d="M12 17v-5" />
      <path d="m9.5 14.5 2.5-2.5 2.5 2.5" />
    </svg>
  );
}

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
    update(key, { error: "Still running. Check that the worker is up." });
    onFinished();
  }

  async function uploadFiles(files: File[]) {
    for (const file of files) {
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
  }

  function handleFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = event.target.files;
    if (!files || files.length === 0) return;
    void uploadFiles(Array.from(files));
    event.target.value = "";
  }

  function handleDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    if (event.dataTransfer.files.length > 0) {
      void uploadFiles(Array.from(event.dataTransfer.files));
    }
  }

  return (
    <div className="upload">
      <label
        className="dropzone"
        onDragOver={(event) => event.preventDefault()}
        onDrop={handleDrop}
      >
        <input
          type="file"
          accept=".pdf,.docx,.txt"
          multiple
          onChange={handleFiles}
        />
        <span className="dropzone-icon">
          <FileUpIcon />
        </span>
        <span className="dropzone-title">Add files to your private index</span>
        <span className="dropzone-types">PDF · DOCX · TXT</span>
        <span className="dropzone-button">Choose files</span>
      </label>

      {uploads.length > 0 && (
        <ul className="rows upload-list">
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
