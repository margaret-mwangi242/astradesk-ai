import { FormEvent, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { api } from "../api";
import type { WorkspaceOutlet } from "../components/WorkspaceLayout";
import { useResource } from "../hooks";
import type { Channel } from "../types";

const TYPES: [string, string, string][] = [
  ["instagram", "Instagram", "Requires Meta app review (instagram_manage_messages)."],
  ["facebook", "Facebook Messenger", "Requires Meta app review (pages_messaging)."],
  ["whatsapp", "WhatsApp Business", "Requires WhatsApp Business Platform access."],
  ["tiktok", "TikTok", "Depends on TikTok API approval and account eligibility."],
  ["website", "Website chat", "Embeddable widget — planned next."],
  ["email", "Business email", "IMAP/SMTP or provider OAuth — planned."],
];

export function ChannelsPage() {
  const { base, workspace } = useOutletContext<WorkspaceOutlet>();
  const channels = useResource<Channel[]>(`${base}/channels`);
  const [type, setType] = useState("instagram");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function act(fn: () => Promise<unknown>) {
    setError(null);
    try { await fn(); await channels.reload(); } catch (e) { setError((e as Error).message); }
  }
  function add(e: FormEvent) {
    e.preventDefault();
    const label = TYPES.find((t) => t[0] === type)?.[1] || type;
    act(async () => { await api(`${base}/channels`, { method: "POST", body: { type, name: name || `${workspace.name} ${label}` } }); setName(""); });
  }

  return (
    <div>
      <h1>Channels</h1>
      <div className="banner">
        <strong>Simulated channels.</strong> Real connections to Instagram, Facebook, WhatsApp and TikTok need official
        platform approval, which AstraDesk does not have yet. Channels added here are mock channels you can use with the
        test-conversation simulator to see how messages from each source appear in the inbox.
      </div>
      {error && <div className="error">{error}</div>}
      <table className="table">
        <thead><tr><th>Channel</th><th>Type</th><th>Status</th><th /></tr></thead>
        <tbody>
          {channels.data?.map((c) => (
            <tr key={c.id}>
              <td><strong>{c.name}</strong> {c.is_mock && <span className="chip">mock</span>}</td>
              <td>{c.type}</td>
              <td><span className={`chip ${c.status === "connected" ? "ok" : "warn"}`}>{c.status}</span></td>
              <td className="row gap-s end">
                {c.type !== "test" && (c.status === "connected"
                  ? <button className="btn small" onClick={() => act(() => api(`${base}/channels/${c.id}`, { method: "PATCH", body: { status: "disconnected" } }))}>Disconnect</button>
                  : <button className="btn small" onClick={() => act(() => api(`${base}/channels/${c.id}`, { method: "PATCH", body: { status: "connected" } }))}>Reconnect</button>)}
                {c.type !== "test" && <button className="btn small ghost" onClick={() => confirm(`Remove ${c.name} and its conversations?`) && act(() => api(`${base}/channels/${c.id}`, { method: "DELETE" }))}>Remove</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <form className="card form" onSubmit={add}>
        <h2>Add a simulated channel</h2>
        <div className="row">
          <label>Type
            <select value={type} onChange={(e) => setType(e.target.value)}>
              {TYPES.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
            </select>
          </label>
          <label className="grow">Display name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. @nairobithreads" /></label>
        </div>
        <p className="muted small">{TYPES.find((t) => t[0] === type)?.[2]}</p>
        <div className="row end"><button className="btn primary">Add mock channel</button></div>
      </form>
    </div>
  );
}
