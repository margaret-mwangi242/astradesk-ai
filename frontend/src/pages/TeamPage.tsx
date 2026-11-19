import { FormEvent, useState } from "react";
import { useNavigate, useOutletContext } from "react-router-dom";
import { api } from "../api";
import type { WorkspaceOutlet } from "../components/WorkspaceLayout";
import { useResource } from "../hooks";
import type { Invitation, Member } from "../types";

const RANK: Record<string, number> = { member: 1, admin: 2, owner: 3 };

export function TeamPage() {
  const { base, workspace } = useOutletContext<WorkspaceOutlet>();
  const nav = useNavigate();
  const myRole = workspace.role || "member";
  const isAdmin = RANK[myRole] >= 2;
  const isOwner = myRole === "owner";
  const members = useResource<Member[]>(`${base}/members`);
  const invites = useResource<Invitation[]>(isAdmin ? `${base}/invitations` : null);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("member");
  const [created, setCreated] = useState<Invitation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  async function act(fn: () => Promise<unknown>) {
    setError(null);
    try { await fn(); await members.reload(); await invites.reload(); } catch (e) { setError((e as Error).message); }
  }

  function sendInvite(e: FormEvent) {
    e.preventDefault();
    act(async () => {
      const inv = await api<Invitation>(`${base}/invitations`, { method: "POST", body: { email, role } });
      setCreated(inv); setCopied(false); setEmail("");
    });
  }

  async function copyLink() {
    try { await navigator.clipboard.writeText(created?.invite_url || ""); setCopied(true); } catch { setCopied(false); }
  }

  return (
    <div>
      <h1>Team</h1>
      <p className="muted">Everyone here can work in the inbox and catalogue. Admins also manage channels, the AI assistant and invitations. Only the owner can change roles or delete the business.</p>
      {error && <div className="error">{error}</div>}

      <table className="table">
        <thead><tr><th>Name</th><th>Email</th><th>Role</th><th /></tr></thead>
        <tbody>
          {members.data?.map((m) => (
            <tr key={m.id}>
              <td><strong>{m.full_name}</strong>{m.is_you && <span className="muted"> (you)</span>}</td>
              <td>{m.email}</td>
              <td>
                {isOwner && m.role !== "owner" ? (
                  <select value={m.role} aria-label={`Role for ${m.full_name}`}
                    onChange={(e) => act(() => api(`${base}/members/${m.id}`, { method: "PATCH", body: { role: e.target.value } }))}>
                    <option value="admin">admin</option><option value="member">member</option>
                  </select>
                ) : <span className="chip">{m.role}</span>}
              </td>
              <td className="row end">
                {m.role !== "owner" && (m.is_you ? (
                  <button className="btn small ghost" onClick={() => confirm(`Leave ${workspace.name}?`) &&
                    act(async () => { await api(`${base}/members/${m.id}`, { method: "DELETE" }); nav("/"); })}>Leave</button>
                ) : RANK[myRole] > RANK[m.role] && (
                  <button className="btn small ghost" onClick={() => confirm(`Remove ${m.full_name}? Their conversations will be unassigned.`) &&
                    act(() => api(`${base}/members/${m.id}`, { method: "DELETE" }))}>Remove</button>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {isAdmin && (
        <>
          <form className="card form" onSubmit={sendInvite}>
            <h2>Invite a teammate</h2>
            <div className="row">
              <label className="grow">Email<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></label>
              <label>Role
                <select value={role} onChange={(e) => setRole(e.target.value)}>
                  <option value="member">Member</option>
                  {isOwner && <option value="admin">Admin</option>}
                </select>
              </label>
            </div>
            <p className="muted small">AstraDesk doesn't send email yet. You'll get a private link to send them yourself (valid 7 days, works once, only for this email address).</p>
            <div className="row end"><button className="btn primary">Create invitation</button></div>
            {created?.invite_url && (
              <div className="banner">
                <div>Invitation for <strong>{created.email}</strong>. Copy this link now; it won't be shown again.</div>
                <pre className="code">{created.invite_url}</pre>
                <button type="button" className="btn small" onClick={copyLink}>{copied ? "Copied" : "Copy link"}</button>
              </div>
            )}
          </form>

          <section className="card" style={{ marginTop: 16 }}>
            <h2>Pending invitations</h2>
            {invites.data?.length ? (
              <ul className="list">
                {invites.data.map((i) => (
                  <li key={i.id}>
                    <span>{i.email} <span className="chip">{i.role}</span> <span className="muted small">expires {new Date(i.expires_at).toLocaleDateString()}</span></span>
                    <button className="btn small ghost" onClick={() => act(() => api(`${base}/invitations/${i.id}`, { method: "DELETE" }))}>Revoke</button>
                  </li>
                ))}
              </ul>
            ) : <p className="muted">No pending invitations.</p>}
          </section>
        </>
      )}
    </div>
  );
}
