export type Source = { filename: string; page: number | null };

export default function Sources({ sources }: { sources: Source[] }) {
  if (sources.length === 0) return null;

  return (
    <ul className="sources">
      {sources.map((source, index) => (
        <li key={index}>
          [{index + 1}] {source.filename}
          {source.page ? ` · page ${source.page}` : ""}
        </li>
      ))}
    </ul>
  );
}
