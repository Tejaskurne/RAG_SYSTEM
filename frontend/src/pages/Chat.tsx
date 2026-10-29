import { useEffect, useRef, useState, type FormEvent } from "react";

import { api } from "../api";
import Message, { type ChatMessage } from "../components/Message";

type Conversation = { id: string; title: string; created_at: string };

type ChatResponse = {
  conversation_id: string;
  answer: string;
  sources: { filename: string; page: number | null }[];
};

export default function Chat() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const endRef = useRef<HTMLDivElement>(null);

  async function loadConversations() {
    try {
      setConversations(await api.get<Conversation[]>("/api/conversations"));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load chats");
    }
  }

  useEffect(() => {
    void loadConversations().finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  async function open(conversation: Conversation) {
    setActiveId(conversation.id);
    setError("");
    setLoading(true);
    try {
      setMessages(
        await api.get<ChatMessage[]>(
          `/api/conversations/${conversation.id}/messages`,
        ),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the chat");
    } finally {
      setLoading(false);
    }
  }

  function newChat() {
    setActiveId(null);
    setMessages([]);
    setError("");
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    const text = input.trim();
    if (!text || busy) return;

    setBusy(true);
    setError("");
    setInput("");
    setMessages((prev) => [
      ...prev,
      { id: `local-user-${Date.now()}`, role: "user", content: text },
    ]);

    try {
      const result = await api.post<ChatResponse>("/api/chat", {
        message: text,
        conversation_id: activeId,
      });
      setActiveId(result.conversation_id);
      setMessages((prev) => [
        ...prev,
        {
          id: `local-assistant-${Date.now()}`,
          role: "assistant",
          content: result.answer,
          sources: result.sources,
        },
      ]);
      void loadConversations();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send the message");
      void loadConversations();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="chat">
      <aside className="sidebar">
        <button onClick={newChat}>New chat</button>
        {conversations.length === 0 ? (
          <p className="muted small">No chats yet.</p>
        ) : (
          <ul>
            {conversations.map((conversation) => (
              <li key={conversation.id}>
                <button
                  className={`chat-link ${conversation.id === activeId ? "active" : ""}`}
                  onClick={() => open(conversation)}
                >
                  {conversation.title}
                </button>
              </li>
            ))}
          </ul>
        )}
      </aside>

      <section className="conversation">
        <div className="messages">
          {loading ? (
            <p className="muted">Loading…</p>
          ) : messages.length === 0 ? (
            <p className="muted">
              Ask a question about your documents. Answers cite the pages they
              used.
            </p>
          ) : (
            messages.map((message) => (
              <Message key={message.id} message={message} />
            ))
          )}
          <div ref={endRef} />
        </div>

        {error && <p className="error">{error}</p>}

        <form className="composer" onSubmit={send}>
          <input
            value={input}
            onChange={(event) => setInput(event.target.value)}
            placeholder={busy ? "Waiting for the answer…" : "Ask about your documents"}
            disabled={busy}
            maxLength={4000}
          />
          <button type="submit" disabled={busy || input.trim() === ""}>
            {busy ? "Thinking…" : "Send"}
          </button>
        </form>
      </section>
    </div>
  );
}
