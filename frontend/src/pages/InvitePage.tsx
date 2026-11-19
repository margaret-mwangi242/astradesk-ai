import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import type { InvitationPreview } from "../types";

export function InvitePage() {
  const { token = "" } = useParams();
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const [preview, setPreview] = useState<InvitationPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<InvitationPreview>(`/invitations/${encodeURIComponent(token)}`).then(setPreview).catch((e) => setError(e.message));
  }, [token]);

  async function accept() {
    setBusy(true); setError(null);
    try {
      const r = await api<{ workspace_id: string }>(`/invitations/${encodeURIComponent(token)}/accept`, { method: "POST" });
      nav(`/w/${r.workspace_id}`, { replace: true });
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  const next = `/invite/${token}`;
  const wrongAccount = user && preview && user.email.toLowerCase() !== preview.email;

  return (
    <div className="auth-wrap">
      <div className="card auth-card">
        <div className="brand-lg">AstraDesk <span>AI</span></div>
        {!preview && !error && <p className="muted">Loading invitation…</p>}
        {error && !preview && <div className="error">{error}</div>}
        {preview && (
          <>
            <h1>Join {preview.workspace_name}</h1>
            <p>
              {preview.invited_by ? `${preview.invited_by} invited you` : "You've been invited"} to join as{" "}
              <strong>{preview.role}</strong>.
            </p>
            <p className="muted small">Invitation for {preview.email} · expires {new Date(preview.expires_at).toLocaleDateString()}</p>
            {error && <div className="error">{error}</div>}
            {!user && (
              <div className="row">
                <Link className="btn primary" to={`/register?next=${encodeURIComponent(next)}&email=${encodeURIComponent(preview.email)}`}>Create account</Link>
                <Link className="btn" to={`/login?next=${encodeURIComponent(next)}&email=${encodeURIComponent(preview.email)}`}>Sign in</Link>
              </div>
            )}
            {user && !wrongAccount && (
              <button className="btn primary" disabled={busy} onClick={accept}>{busy ? "Joining…" : "Accept invitation"}</button>
            )}
            {wrongAccount && (
              <>
                <div className="error">You're signed in as {user.email}. This invitation is for {preview.email}.</div>
                <button className="btn" onClick={logout}>Sign out and switch account</button>
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}
