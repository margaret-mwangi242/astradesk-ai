import { FormEvent, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth";

export function AuthPage({ mode }: { mode: "login" | "register" }) {
  const { login, register } = useAuth();
  const nav = useNavigate();
  const [params] = useSearchParams();
  // Only allow same-app relative paths as redirect targets (no open redirects).
  const rawNext = params.get("next") || "/";
  const next = rawNext.startsWith("/") && !rawNext.startsWith("//") ? rawNext : "/";
  const carry = next !== "/" ? `?next=${encodeURIComponent(next)}` : "";
  const [name, setName] = useState("");
  const [email, setEmail] = useState(params.get("email") || "");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      if (mode === "login") await login(email, password);
      else await register(name, email, password);
      nav(next, { replace: true });
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  return (
    <div className="auth-wrap">
      <form className="card auth-card" onSubmit={submit}>
        <div className="brand-lg">AstraDesk <span>AI</span></div>
        <h1>{mode === "login" ? "Sign in" : "Create your account"}</h1>
        {mode === "register" && (
          <label>Full name<input value={name} onChange={(e) => setName(e.target.value)} required minLength={2} /></label>
        )}
        <label>Email<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></label>
        <label>Password
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required
            minLength={mode === "register" ? 12 : 1} />
          {mode === "register" && <small className="muted">At least 12 characters.</small>}
        </label>
        {error && <div className="error">{error}</div>}
        <button className="btn primary" disabled={busy}>{busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}</button>
        <p className="muted">
          {mode === "login" ? <>New to AstraDesk? <Link to={`/register${carry}`}>Create an account</Link></>
            : <>Already have an account? <Link to={`/login${carry}`}>Sign in</Link></>}
        </p>
      </form>
    </div>
  );
}
