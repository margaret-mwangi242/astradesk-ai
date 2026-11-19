import { FormEvent, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { api } from "../api";
import type { WorkspaceOutlet } from "../components/WorkspaceLayout";
import { useResource } from "../hooks";
import type { Channel, Integrations } from "../types";

const TYPES: [string, string, string][] = [
  ["website", "Website chat", "Live: paste the embed code on your website and visitors can chat with your assistant."],
  ["instagram", "Instagram", "Simulated. Real connection requires Meta app review (instagram_manage_messages)."],
  ["facebook", "Facebook Messenger", "Simulated. Real connection requires Meta app review (pages_messaging)."],
  ["whatsapp", "WhatsApp Business", "Simulated. Real connection requires WhatsApp Business Platform access."],
  ["tiktok", "TikTok", "Simulated. Depends on TikTok API approval and account eligibility."],
  ["email", "Business email", "Simulated. IMAP/SMTP or provider OAuth is planned."],
];

export function ChannelsPage() {
  const { base, workspace } = useOutletContext<WorkspaceOutlet>();
  const channels = useResource<Channel[]>(`${base}/channels`);
  const [type, setType] = useState("website");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [phoneId, setPhoneId] = useState("");
  const integrations = useResource<Integrations>("/integrations");
  const waReady = !!integrations.data?.whatsapp.configured;
  const realWhatsApp = type === "whatsapp" && waReady;

  async function act(fn: () => Promise<unknown>) {
    setError(null);
    try { await fn(); await channels.reload(); } catch (e) { setError((e as Error).message); }
  }
  function add(e: FormEvent) {
    e.preventDefault();
    const label = TYPES.find((t) => t[0] === type)?.[1] || type;
    const body: Record<string, string> = { type, name: name || `${workspace.name} ${label}` };
    if (realWhatsApp) body.phone_number_id = phoneId.trim();
    act(async () => { await api(`${base}/channels`, { method: "POST", body }); setName(""); setPhoneId(""); });
  }

  const websites = channels.data?.filter((c) => c.type === "website") || [];

  return (
    <div>
      <h1>Channels</h1>
      <div className="banner">
        <strong>Website chat is live.</strong>{" "}
        {waReady
          ? <>WhatsApp can be connected for real on this server. </>
          : <>WhatsApp isn't enabled on this server yet, so WhatsApp channels are simulated. </>}
        Instagram, Facebook, TikTok and email channels are <strong>simulated</strong> until official platform approval is
        in place; use simulated channels with the test-conversation simulator to see how messages will appear in the inbox.
      </div>
      {error && <div className="error">{error}</div>}
      <table className="table">
        <thead><tr><th>Channel</th><th>Type</th><th>Status</th><th /></tr></thead>
        <tbody>
          {channels.data?.map((c) => (
            <tr key={c.id}>
              <td>
                <strong>{c.name}</strong> {c.is_mock ? <span className="chip">simulated</span> : <span className="chip ok">live</span>}
                {c.display_phone_number && <div className="muted small">{c.display_phone_number}</div>}
              </td>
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

      {websites.map((c) => <WebsiteWidget key={c.id} channel={c} base={base} onChange={channels.reload} />)}

      <form className="card form" onSubmit={add}>
        <h2>Add a channel</h2>
        <div className="row">
          <label>Type
            <select value={type} onChange={(e) => setType(e.target.value)}>
              {TYPES.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
            </select>
          </label>
          <label className="grow">Display name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Main website" /></label>
        </div>
        {realWhatsApp ? (
          <>
            <label>WhatsApp phone-number ID
              <input value={phoneId} onChange={(e) => setPhoneId(e.target.value)} inputMode="numeric" pattern="\d{5,30}" required
                placeholder="From Meta App Dashboard → WhatsApp → API Setup" list="wa-ids" />
              <datalist id="wa-ids">{integrations.data?.whatsapp.allowed_phone_number_ids.map((id) => <option key={id} value={id} />)}</datalist>
            </label>
            <p className="muted small">
              Customers' WhatsApp messages will be answered by your assistant and appear in the inbox. Meta's webhook must point to{" "}
              <code>{integrations.data?.whatsapp.webhook_url}</code> (set up once by the server operator). Replies are only possible
              within 24 hours of the customer's last message.
            </p>
          </>
        ) : <p className="muted small">{TYPES.find((t) => t[0] === type)?.[2]}</p>}
        <div className="row end"><button className="btn primary">{realWhatsApp ? "Connect WhatsApp" : "Add channel"}</button></div>
      </form>
    </div>
  );
}

function WebsiteWidget({ channel, base, onChange }: { channel: Channel; base: string; onChange: () => void }) {
  const [origins, setOrigins] = useState(channel.allowed_origins.join("\n"));
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const url = `${base}/channels/${channel.id}`;

  async function run(fn: () => Promise<unknown>, okText: string) {
    setMsg(null);
    try { await fn(); setMsg({ ok: true, text: okText }); onChange(); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }
  async function copy() {
    try { await navigator.clipboard.writeText(channel.embed_snippet || ""); setMsg({ ok: true, text: "Embed code copied." }); }
    catch { setMsg({ ok: false, text: "Copy failed; select the code and copy it manually." }); }
  }

  return (
    <section className="card form">
      <h2>Website chat: {channel.name}</h2>
      <p className="muted small">Paste this code just before <code>&lt;/body&gt;</code> on every page where the chat bubble should appear.</p>
      <pre className="code">{channel.embed_snippet}</pre>
      <div className="row gap-s">
        <button type="button" className="btn small" onClick={copy}>Copy embed code</button>
        {channel.demo_url && <a className="btn small" href={channel.demo_url} target="_blank" rel="noreferrer">Open test page</a>}
        <button type="button" className="btn small ghost"
          onClick={() => confirm("Generate a new embed code? The current code will stop working immediately.") &&
            run(() => api(`${url}/rotate-token`, { method: "POST" }), "New embed code generated. Update your website.")}>
          Regenerate code
        </button>
      </div>
      <label>Websites allowed to show this chat (one per line, leave empty to allow any site)
        <textarea rows={2} value={origins} onChange={(e) => setOrigins(e.target.value)} placeholder="https://www.myshop.co.ke" />
      </label>
      <div className="row end">
        <button type="button" className="btn small primary"
          onClick={() => run(() => api(url, { method: "PATCH", body: { allowed_origins: origins.split(/\s+/).filter(Boolean) } }), "Allowed websites saved.")}>
          Save allowed websites
        </button>
      </div>
      {msg && <div className={msg.ok ? "success" : "error"}>{msg.text}</div>}
    </section>
  );
}
