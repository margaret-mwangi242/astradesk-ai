import { FormEvent, useEffect, useMemo, useState } from "react";
import { useNavigate, useOutletContext } from "react-router-dom";
import { api } from "../api";
import type { WorkspaceOutlet } from "../components/WorkspaceLayout";
import type { Workspace } from "../types";

function timezoneList(current: string): string[] {
  const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
  const list = intl.supportedValuesOf?.("timeZone") ?? [];
  return Array.from(new Set(["UTC", current, ...list])).filter(Boolean);
}

export function SettingsPage() {
  const { workspace, base, refreshWorkspace } = useOutletContext<WorkspaceOutlet>();
  const nav = useNavigate();
  const role = workspace.role || "member";
  const canEdit = role === "owner" || role === "admin";
  const [form, setForm] = useState(() => pick(workspace));
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmName, setConfirmName] = useState("");
  const zones = useMemo(() => timezoneList(workspace.timezone), [workspace.timezone]);

  useEffect(() => { setForm(pick(workspace)); }, [workspace]);

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setMsg(null);
    try {
      await api<Workspace>(base, { method: "PATCH", body: form });
      refreshWorkspace();
      setMsg({ ok: true, text: "Settings saved." });
    } catch (err) { setMsg({ ok: false, text: (err as Error).message }); }
    finally { setBusy(false); }
  }

  async function remove() {
    try { await api(base, { method: "DELETE" }); nav("/", { replace: true }); }
    catch (err) { setMsg({ ok: false, text: (err as Error).message }); }
  }

  return (
    <div>
      <h1>Settings</h1>
      {!canEdit && <div className="banner">Only owners and admins can change these settings.</div>}
      <form className="card form" onSubmit={save}>
        <h2>Business profile</h2>
        <fieldset disabled={!canEdit || busy} className="plain">
          <label>Business name<input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required minLength={2} maxLength={200} /></label>
          <label>What do you sell?<textarea rows={2} value={form.description} maxLength={2000} onChange={(e) => setForm({ ...form, description: e.target.value })} /></label>
          <div className="row">
            <label className="grow">Timezone
              <input list="tz-list" value={form.timezone} onChange={(e) => setForm({ ...form, timezone: e.target.value })} required />
              <datalist id="tz-list">{zones.map((z) => <option key={z} value={z} />)}</datalist>
              <small className="muted">Daily summaries and weekly reports follow this timezone's midnight.</small>
            </label>
            <label>Country<input value={workspace.country} disabled /></label>
            <label>Currency<input value={workspace.currency} disabled /></label>
          </div>
          <small className="muted">Country and currency can't be changed after the business is created, so existing prices stay unambiguous.</small>

          <h2 style={{ marginTop: 16 }}>Reports</h2>
          <label className="inline">
            <input type="checkbox" checked={form.daily_summary_enabled} onChange={(e) => setForm({ ...form, daily_summary_enabled: e.target.checked })} />
            Save a daily summary after midnight and alert me
          </label>
          <label className="inline">
            <input type="checkbox" checked={form.weekly_report_enabled} onChange={(e) => setForm({ ...form, weekly_report_enabled: e.target.checked })} />
            Save a weekly report every Monday and alert me
          </label>
          <small className="muted">"Today so far" and "This week so far" on the Overview page stay available either way.</small>
        </fieldset>
        {msg && <div className={msg.ok ? "success" : "error"}>{msg.text}</div>}
        {canEdit && <div className="row end"><button className="btn primary" disabled={busy}>{busy ? "Saving…" : "Save settings"}</button></div>}
      </form>

      {role === "owner" && (
        <section className="card form danger">
          <h2>Delete this business</h2>
          <p className="muted small">Permanently deletes {workspace.name} with its catalogue, conversations, channels, team access and reports. This can't be undone.</p>
          <label>Type <strong>{workspace.name}</strong> to confirm<input value={confirmName} onChange={(e) => setConfirmName(e.target.value)} /></label>
          <div className="row end">
            <button type="button" className="btn danger-btn" disabled={confirmName !== workspace.name} onClick={remove}>Delete business</button>
          </div>
        </section>
      )}
    </div>
  );
}

function pick(w: Workspace) {
  return {
    name: w.name, description: w.description, timezone: w.timezone,
    daily_summary_enabled: w.daily_summary_enabled, weekly_report_enabled: w.weekly_report_enabled,
  };
}
