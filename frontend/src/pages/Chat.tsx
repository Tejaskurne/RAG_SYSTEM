import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import { useNavigate, useOutletContext, useParams } from "react-router-dom";

import { api } from "../api";
import Message from "../components/Message";
import type { ChatMessage, ShellContext, Source } from "../types";

type ChatResponse = {
  conversation_id: string;
  answer: string;
  sources: Source[];
};

export default function Chat() {
  const { conversationId } = useParams();
  const activeId = conversationId ?? null;
  const navigate = useNavigate();
  const { conversations, reloadConversations, openSidebar } =
    useOutletContext<ShellContext>();

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [editingId, setEditingId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const activeIdRef = useRef(activeId);

  useEffect(() => {
    let alive = true;
    activeIdRef.current = activeId;
    setError("");
    setEditingId(null);
    setInput("");
    if (inputRef.current) inputRef.current.style.height = "auto";

    if (!activeId) {
      setMessages([]);
      setLoading(false);
      return;
    }

    setLoading(true);
    api
      .get<ChatMessage[]>(`/api/conversations/${activeId}/messages`)
      .then((loaded) => {
        if (alive) setMessages(loaded);
      })
      .catch((err) => {
        if (alive) {
          setMessages([]);
          setError(
            err instanceof Error ? err.message : "Could not load the chat",
          );
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });

    return () => {
      alive = false;
    };
  }, [activeId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  function grow(event: ChangeEvent<HTMLTextAreaElement>) {
    setInput(event.target.value);
    event.target.style.height = "auto";
    event.target.style.height = `${Math.min(event.target.scrollHeight, 200)}px`;
  }

  function resetComposer() {
    setInput("");
    setEditingId(null);
    if (inputRef.current) inputRef.current.style.height = "auto";
  }

  function startEdit(message: ChatMessage) {
    if (busy || typeof message.id !== "number") return;
    setEditingId(message.id);
    setInput(message.content);
    setError("");
    requestAnimationFrame(() => {
      const field = inputRef.current;
      if (!field) return;
      field.focus();
      field.style.height = "auto";
      field.style.height = `${Math.min(field.scrollHeight, 200)}px`;
      field.setSelectionRange(field.value.length, field.value.length);
    });
  }

  async function send(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    const text = input.trim();
    if (!text || busy) return;

    const startedIn = activeId;
    const wasEditing = editingId;
    const previous = messages;
    const base =
      wasEditing === null
        ? previous
        : previous.filter((message) => Number(message.id) < wasEditing);
    const localUser: ChatMessage = {
      id: `local-user-${Date.now()}`,
      role: "user",
      content: text,
    };

    setBusy(true);
    setError("");
    resetComposer();
    setMessages([...base, localUser]);

    try {
      const result = await api.post<ChatResponse>("/api/chat", {
        message: text,
        conversation_id: activeId,
        edit_message_id: wasEditing ?? undefined,
      });
      // The user may have opened another chat while waiting.
      if (activeIdRef.current !== startedIn) return;
      const assistant: ChatMessage = {
        id: `local-assistant-${Date.now()}`,
        role: "assistant",
        content: result.answer,
        sources: result.sources,
      };
      setMessages([...base, localUser, assistant]);
      void reloadConversations();

      if (!activeId) {
        // The route change loads the saved turn with its real ids.
        navigate(`/chat/${result.conversation_id}`, { replace: true });
        return;
      }

      // Swap optimistic turns for saved ones so they can be edited immediately.
      try {
        const saved = await api.get<ChatMessage[]>(
          `/api/conversations/${activeId}/messages`,
        );
        if (activeIdRef.current === startedIn) setMessages(saved);
      } catch {
        // Keep the optimistic turns; ids return on the next reload.
      }
    } catch (err) {
      // The user may have opened another chat while this request was failing.
      if (activeIdRef.current !== startedIn) return;
      setMessages(previous);
      setInput(text);
      setEditingId(wasEditing);
      setError(err instanceof Error ? err.message : "Could not send the message");
    } finally {
      setBusy(false);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void send();
    }
  }

  const title =
    conversations.find((conversation) => conversation.id === activeId)?.title ??
    messages.find((message) => message.role === "user")?.content ??
    "New chat";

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
        <h1 className="page-title" title={title}>
          {title}
        </h1>
      </header>

      <div className="chat-scroll">
        <div className="chat-content">
          {loading ? (
            <p className="muted">Loading…</p>
          ) : messages.length === 0 ? (
            <div className="empty-state">
              <h2>How can I help?</h2>
              <p className="muted">
                Ask a question about your uploaded documents.
              </p>
            </div>
          ) : (
            messages.map((message) => (
              <Message key={message.id} message={message} onEdit={startEdit} />
            ))
          )}

          {busy && (
            <div className="message assistant">
              <span className="bot-mark" aria-hidden="true" />
              <div className="message-body">
                <div className="typing" aria-label="Thinking">
                  <span />
                  <span />
                  <span />
                </div>
              </div>
            </div>
          )}

          <div ref={endRef} />
        </div>
      </div>

      <form className="composer-wrap" onSubmit={send}>
        <div className="composer-inner">
          {editingId !== null && (
            <div className="editing-pill">
              <span>Editing an earlier question</span>
              <button type="button" className="link" onClick={resetComposer}>
                Cancel
              </button>
            </div>
          )}

          {error && <p className="error">{error}</p>}

          <div className="composer">
            <textarea
              ref={inputRef}
              rows={1}
              value={input}
              onChange={grow}
              onKeyDown={onKeyDown}
              placeholder="Ask about your documents"
              aria-label="Message"
              maxLength={4000}
              disabled={busy}
            />
            <div className="composer-actions">
              <button
                className="composer-add"
                type="button"
                onClick={() => navigate("/documents")}
                aria-label="Add documents"
                title="Add documents"
              >
                +
              </button>
              <button
                className="send"
                type="submit"
                disabled={busy || input.trim() === ""}
                aria-label="Send message"
              >
                {busy ? "…" : "↑"}
              </button>
            </div>
          </div>
          <p className="composer-note">
            Answers come from your uploaded documents. Check important details
            in the sources.
          </p>
        </div>
      </form>
    </div>
  );
}
