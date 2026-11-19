import { NavLink, Outlet, useNavigate, useParams } from "react-router-dom";
import { useEffect } from "react";
import { useAuth } from "../auth";
import { useResource } from "../hooks";
import { useLiveEvent, useLiveStream } from "../live";
import type { Notification, Workspace } from "../types";

export interface WorkspaceOutlet { workspace: Workspace; base: string; refreshNotifications: () => void; refreshWorkspace: () => void }

export function WorkspaceLayout() {
  const { workspaceId } = useParams();
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const base = `/workspaces/${workspaceId}`;
  const { data: workspace, error, reload: refreshWorkspace } = useResource<Workspace>(base);
  const notes = useResource<Notification[]>(`${base}/notifications?unread_only=true`);

  const live = useLiveStream(workspaceId);
  useLiveEvent((e) => { if (e.type === "notification.created" || e.type === "resync") notes.reload(); });
  // Slow fallback refresh in case the live connection is down.
  useEffect(() => {
    const t = setInterval(() => notes.reload(), 60000);
    return () => clearInterval(t);
  }, [notes.reload]);

  if (error) return <div className="center"><div className="error">{error}</div><button className="btn" onClick={() => nav("/")}>Back</button></div>;
  if (!workspace) return <div className="center muted">Loading…</div>;
  const unread = notes.data?.length || 0;

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">AstraDesk <span>AI</span></div>
        <button className="ws-switch" onClick={() => nav("/")} title="Switch business">{workspace.name} ▾</button>
        <nav>
          <NavLink end to=".">Overview</NavLink>
          <NavLink to="inbox">Inbox {unread > 0 && <span className="badge">{unread}</span>}</NavLink>
          <NavLink to="products">Catalogue</NavLink>
          <NavLink to="assistant">AI assistant</NavLink>
          <NavLink to="channels">Channels</NavLink>
          <NavLink to="team">Team</NavLink>
          <NavLink to="settings">Settings</NavLink>
        </nav>
        <div className="sidebar-foot">
          <span className={`live-dot ${live}`} title={live === "live" ? "Live updates on" : "Live updates reconnecting; refreshing every minute"}>
            {live === "live" ? "Live" : live === "connecting" ? "Connecting…" : "Reconnecting…"}
          </span>
          <span className="muted">{user?.full_name}</span>
          <button className="btn ghost small" onClick={logout}>Sign out</button>
        </div>
      </aside>
      <main className="main">
        <Outlet context={{ workspace, base, refreshNotifications: notes.reload, refreshWorkspace } satisfies WorkspaceOutlet} />
      </main>
    </div>
  );
}
