import Markdown from "./Markdown";
import Sources from "./Sources";
import type { ChatMessage } from "../types";

export default function Message({
  message,
  onEdit,
}: {
  message: ChatMessage;
  onEdit?: (message: ChatMessage) => void;
}) {
  return (
    <div className={`message ${message.role}`}>
      {message.role === "assistant" && (
        <span className="bot-mark" aria-hidden="true" />
      )}

      <div className="message-body">
        <div className="bubble">
          <Markdown text={message.content} />
        </div>

        {message.role === "assistant" && message.sources && (
          <Sources sources={message.sources} />
        )}

        {message.role === "user" && onEdit && typeof message.id === "number" && (
          <button className="edit-button" onClick={() => onEdit(message)}>
            Edit
          </button>
        )}
      </div>
    </div>
  );
}
