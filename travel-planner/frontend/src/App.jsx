import { Link, Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import AuthPage from "./pages/AuthPage";
import Dashboard from "./pages/Dashboard";
import TripFormPage from "./pages/TripFormPage";
import TripPage from "./pages/TripPage";

function Protected({ children }) {
  const { user, loading } = useAuth();
  if (loading) return <p className="center muted">Loading...</p>;
  return user ? children : <Navigate to="/login" replace />;
}

function Header() {
  const { user, logout } = useAuth();
  return (
    <header className="topbar">
      <Link to="/" className="brand">Business Travel Planner</Link>
      {user && (
        <div className="topbar-right">
          <span className="muted">{user.name}{user.company ? ` · ${user.company}` : ""}</span>
          <button className="btn small ghost" onClick={logout}>Sign out</button>
        </div>
      )}
    </header>
  );
}

export default function App() {
  return (
    <>
      <Header />
      <main className="container">
        <Routes>
          <Route path="/login" element={<AuthPage />} />
          <Route path="/" element={<Protected><Dashboard /></Protected>} />
          <Route path="/trips/new" element={<Protected><TripFormPage /></Protected>} />
          <Route path="/trips/:id" element={<Protected><TripPage /></Protected>} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </>
  );
}
