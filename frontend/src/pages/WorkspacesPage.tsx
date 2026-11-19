import { FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { useResource } from "../hooks";
import type { Workspace } from "../types";

export function WorkspacesPage() {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const { data: workspaces, error } = useResource<Workspace[]>("/workspaces");
  const [form, setForm] = useState({ name: "", country: "KE", currency: "KES", timezone: "Africa/Nairobi", description: "" });
  const [formError, setFormError] = useState<string | null>(null);

  async function create(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    try {
      const ws = await api<Workspace>("/workspaces", { method: "POST", body: form });
      nav(`/w/${ws.id}`);
    } catch (err) { setFormError((err as Error).message); }
  }

  return (
    <div className="page-narrow">
      <header className="topbar">
        <div className="brand">AstraDesk <span>AI</span></div>
        <div className="row">
          <span className="muted">{user?.full_name}</span>
          <button className="btn ghost" onClick={logout}>Sign out</button>
        </div>
      </header>
      <h1>Your businesses</h1>
      {error && <div className="error">{error}</div>}
      <div className="grid-cards">
        {workspaces?.map((w) => (
          <Link key={w.id} to={`/w/${w.id}`} className="card ws-card">
            <strong>{w.name}</strong>
            <span className="muted">{w.country} · {w.currency} · {w.role}</span>
          </Link>
        ))}
        {workspaces?.length === 0 && <p className="muted">No businesses yet — register your first one below.</p>}
      </div>

      <form className="card form" onSubmit={create}>
        <h2>Register a business</h2>
        <label>Business name<input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required minLength={2} /></label>
        <div className="row">
          <label>Country (ISO code)<input value={form.country} maxLength={2} onChange={(e) => setForm({ ...form, country: e.target.value })} required /></label>
          <label>Currency<input value={form.currency} maxLength={3} onChange={(e) => setForm({ ...form, currency: e.target.value })} required /></label>
          <label>Timezone<input value={form.timezone} onChange={(e) => setForm({ ...form, timezone: e.target.value })} /></label>
        </div>
        <label>What do you sell?<textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} rows={2} /></label>
        {formError && <div className="error">{formError}</div>}
        <button className="btn primary">Create workspace</button>
      </form>
    </div>
  );
}
