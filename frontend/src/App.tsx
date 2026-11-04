import { useCallback, useEffect, useState } from "react";
import {
  Navigate,
  NavLink,
  Outlet,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from "react-router-dom";

import { api, type User } from "./api";
import Chat from "./pages/Chat";
import Documents from "./pages/Documents";
import Login from "./pages/Login";
import type { Conversation, ShellContext } from "./types";

function Shell({ me, onLogout }: { me: User | null; onLogout: () => void }) {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [drawer, setDrawer] = useState(false);
  const [error, setError] = useState("");
  const location = useLocation();
  const navigate = useNavigate();

  const reloadConversations = useCallback(async () => {
    try {
      setConversations(await api.get<Conversation[]>("/api/conversations"));
    } catch {
      // The sidebar keeps the last list; the pages show their own errors.
    }
  }, []);

  useEffect(() => {
    if (!me) return;
    void reloadConversations();
  }, [me, reloadConversations]);

  useEffect(() => {
    setDrawer(false);
    setError("");
  }, [location.pathname]);

  if (!me) return <Navigate to="/login" replace />;

  async function remove(conversation: Conversation) {
    if (!window.confirm(`Delete "${conversation.title}"?`)) return;
    try {
      await api.del(`/api/conversations/${conversation.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete the chat");
      return;
    }
    setError("");
    await reloadConversations();
    if (location.pathname === `/chat/${conversation.id}`) navigate("/chat");
  }

  const activeId = location.pathname.startsWith("/chat/")
    ? location.pathname.slice("/chat/".length)
    : null;
  const onDocuments = location.pathname.startsWith("/documents");

  const context: ShellContext = {
    conversations,
    reloadConversations,
    openSidebar: () => setDrawer(true),
  };

  return (
    <div className="shell">
      <aside className={`sidebar ${drawer ? "open" : ""}`}>
        <div className="sidebar-brand">
          <span className="brand-mark" aria-hidden="true" />
          Private RAG
        </div>

        <button className="new-chat" onClick={() => navigate("/chat")}>
          <span aria-hidden="true">+</span> New chat
        </button>

        {onDocuments && (
          <NavLink to="/documents" className="documents-button">
            Documents
          </NavLink>
        )}

        <div className="sidebar-history">
          <p className="sidebar-label">Chats</p>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          {conversations.length === 0 ? (
            <p className="muted">No chats yet.</p>
          ) : (
            <ul className="conversation-list">
              {conversations.map((conversation) => (
                <li
                  key={conversation.id}
                  className={`conversation-item ${
                    conversation.id === activeId ? "active" : ""
                  }`}
                >
                  <NavLink
                    to={`/chat/${conversation.id}`}
                    className="conversation-link"
                    title={conversation.title}
                  >
                    {conversation.title}
                  </NavLink>
                  <button
                    className="conversation-delete"
                    aria-label={`Delete ${conversation.title}`}
                    title="Delete chat"
                    onClick={() => void remove(conversation)}
                  >
                    ×
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="sidebar-footer">
          {!onDocuments && (
            <NavLink to="/documents" className="sidebar-nav">
              Documents
            </NavLink>
          )}
          <span className="sidebar-email" title={me.email}>
            {me.email}
          </span>
          <button className="link" onClick={onLogout}>
            Log out
          </button>
        </div>
      </aside>

      {drawer && <div className="backdrop" onClick={() => setDrawer(false)} />}

      <main className="main">
        <Outlet context={context} />
      </main>
    </div>
  );
}

export default function App() {
  const [me, setMe] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();

  useEffect(() => {
    api
      .get<User>("/api/auth/me")
      .then(setMe)
      .catch(() => setMe(null))
      .finally(() => setLoading(false));
  }, []);

  async function logout() {
    await api.post("/api/auth/logout").catch(() => undefined);
    setMe(null);
    navigate("/login");
  }

  if (loading) return <p className="center">Loading…</p>;

  return (
    <Routes>
      <Route
        path="/login"
        element={
          me ? <Navigate to="/documents" replace /> : <Login onAuthed={setMe} />
        }
      />
      <Route element={<Shell me={me} onLogout={logout} />}>
        <Route path="/documents" element={<Documents />} />
        <Route path="/chat" element={<Chat />} />
        <Route path="/chat/:conversationId" element={<Chat />} />
      </Route>
      <Route path="*" element={<Navigate to="/documents" replace />} />
    </Routes>
  );
}
