import Sources, { type Source } from "./Sources";

export type ChatMessage = {
  id: string;
  role: string;
  content: string;
  sources?: Source[] | null;
};

export default function Message({ message }: { message: ChatMessage }) {
  return (
    <div className={`message ${message.role}`}>
      <div className="bubble">{message.content}</div>
      {message.role === "assistant" && message.sources && (
        <Sources sources={message.sources} />
      )}
    </div>
  );
}
