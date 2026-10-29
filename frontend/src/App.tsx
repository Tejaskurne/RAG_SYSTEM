import { useEffect, useState } from "react";
import {
  Navigate,
  NavLink,
  Outlet,
  Route,
  Routes,
  useNavigate,
} from "react-router-dom";

import { api, type User } from "./api";
import Documents from "./pages/Documents";
import Login from "./pages/Login";

function Shell({ me, onLogout }: { me: User | null; onLogout: () => void }) {
  if (!me) return <Navigate to="/login" replace />;

  return (
    <div className="app">
      <header className="topbar">
        <strong>Private RAG</strong>
        <nav>
          <NavLink to="/documents">Documents</NavLink>
          <NavLink to="/chat">Chat</NavLink>
        </nav>
        <div className="who">
          <span>{me.email}</span>
          <button className="link" onClick={onLogout}>
            Log out
          </button>
        </div>
      </header>
      <main>
        <Outlet />
      </main>
    </div>
  );
}

function Placeholder({ title }: { title: string }) {
  return (
    <section className="card">
      <h2>{title}</h2>
      <p>Coming soon.</p>
    </section>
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
          me ? (
            <Navigate to="/documents" replace />
          ) : (
            <Login onAuthed={setMe} />
          )
        }
      />
      <Route element={<Shell me={me} onLogout={logout} />}>
        <Route path="/documents" element={<Documents />} />
        <Route path="/chat" element={<Placeholder title="Chat" />} />
      </Route>
      <Route path="*" element={<Navigate to="/documents" replace />} />
    </Routes>
  );
}
