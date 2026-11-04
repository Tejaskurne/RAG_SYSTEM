import type { Source } from "../types";

function FileIcon() {
  return (
    <svg
      width="15"
      height="15"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8z" />
      <path d="M14 3v5h5" />
    </svg>
  );
}

export default function Sources({ sources }: { sources: Source[] }) {
  if (sources.length === 0) return null;

  return (
    <div className="sources-block">
      <p className="sources-title">Sources</p>
      <ul className="sources">
        {sources.map((source, index) => (
          <li
            key={index}
            className="source-chip"
            title={`Source [${source.marker ?? index + 1}]`}
          >
            <span className="source-icon">
              <FileIcon />
            </span>
            <span>
              {source.filename}
              {source.page ? `, p. ${source.page}` : ""}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
