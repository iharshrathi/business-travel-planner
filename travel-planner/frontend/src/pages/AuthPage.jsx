import { useState } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "../auth";

export default function AuthPage() {
  const { user, login, register } = useAuth();
  const [mode, setMode] = useState("login");
  const [form, setForm] = useState({ name: "", company: "", email: "", password: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to="/" replace />;
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });

  async function submit(e) {
    e.preventDefault();
    setError("");
    if (!form.email.includes("@")) return setError("Enter a valid email address.");
    if (mode === "register" && form.password.length < 8) return setError("Password must be at least 8 characters.");
    if (mode === "register" && !form.name.trim()) return setError("Enter your name.");
    setBusy(true);
    try {
      if (mode === "login") await login(form.email, form.password);
      else await register(form);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card" style={{ maxWidth: 420, margin: "3rem auto" }}>
      <h1>{mode === "login" ? "Sign in" : "Create your account"}</h1>
      <p className="muted">Plan business trips that follow your company travel policy.</p>
      <form onSubmit={submit}>
        {mode === "register" && (
          <>
            <div className="field"><label htmlFor="name">Full name</label><input id="name" value={form.name} onChange={set("name")} /></div>
            <div className="field"><label htmlFor="company">Company</label><input id="company" value={form.company} onChange={set("company")} /></div>
          </>
        )}
        <div className="field"><label htmlFor="email">Work email</label><input id="email" type="email" value={form.email} onChange={set("email")} /></div>
        <div className="field"><label htmlFor="password">Password</label><input id="password" type="password" value={form.password} onChange={set("password")} /></div>
        {error && <div className="error" role="alert">{error}</div>}
        <button className="btn" disabled={busy}>{busy ? "Please wait…" : mode === "login" ? "Sign in" : "Register"}</button>
      </form>
      <p className="muted" style={{ marginTop: "1rem" }}>
        {mode === "login" ? "New here? " : "Already registered? "}
        <a href="#switch" onClick={(e) => { e.preventDefault(); setError(""); setMode(mode === "login" ? "register" : "login"); }}>
          {mode === "login" ? "Create an account" : "Sign in"}
        </a>
      </p>
    </div>
  );
}
