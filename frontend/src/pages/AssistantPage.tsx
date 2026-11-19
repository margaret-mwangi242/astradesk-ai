import { FormEvent, useEffect, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { api } from "../api";
import type { WorkspaceOutlet } from "../components/WorkspaceLayout";
import { useResource } from "../hooks";
import type { Assistant } from "../types";

export function AssistantPage() {
  const { base } = useOutletContext<WorkspaceOutlet>();
  const { data, setData } = useResource<Assistant>(`${base}/assistant`);
  const [form, setForm] = useState<Assistant | null>(null);
  const [keywords, setKeywords] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (data) { setForm(data); setKeywords(data.handover_keywords.join(", ")); }
  }, [data]);
  if (!form) return <p className="muted">Loading…</p>;
  const set = (patch: Partial<Assistant>) => setForm({ ...form, ...patch });

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    try {
      const updated = await api<Assistant>(`${base}/assistant`, {
        method: "PATCH",
        body: {
          name: form.name, purpose: form.purpose, instructions: form.instructions, status: form.status, tone: form.tone,
          greeting_message: form.greeting_message, fallback_message: form.fallback_message,
          business_policies: form.business_policies, auto_reply_enabled: form.auto_reply_enabled,
          handover_keywords: keywords.split(",").map((k) => k.trim()).filter(Boolean),
        },
      });
      setData(updated);
      setMsg({ ok: true, text: "Saved." });
    } catch (err) { setMsg({ ok: false, text: (err as Error).message }); }
  }

  return (
    <form className="form card" onSubmit={save}>
      <h1>AI assistant</h1>
      <p className="muted">
        Your assistant answers only from your approved catalogue and the policies below. Anything it cannot
        verify is handed to your team.
      </p>
      <div className="row">
        <label className="grow">Assistant name<input value={form.name} onChange={(e) => set({ name: e.target.value })} required /></label>
        <label>Status
          <select value={form.status} onChange={(e) => set({ status: e.target.value })}>
            <option value="active">Active</option><option value="paused">Paused</option><option value="draft">Draft</option>
          </select>
        </label>
        <label>Tone
          <select value={form.tone} onChange={(e) => set({ tone: e.target.value })}>
            <option value="friendly">Friendly</option><option value="professional">Professional</option>
            <option value="playful">Playful</option><option value="concise">Concise</option>
          </select>
        </label>
      </div>
      <label className="inline"><input type="checkbox" checked={form.auto_reply_enabled} onChange={(e) => set({ auto_reply_enabled: e.target.checked })} /> Reply to customers automatically</label>
      <label>Greeting message<input value={form.greeting_message} onChange={(e) => set({ greeting_message: e.target.value })} /></label>
      <label>Handover message (sent when a human is needed)<input value={form.fallback_message} onChange={(e) => set({ fallback_message: e.target.value })} /></label>
      <label>Business policies
        <textarea rows={5} value={form.business_policies} onChange={(e) => set({ business_policies: e.target.value })}
          placeholder={"We deliver within Nairobi in 24 hours for KSh 200.\nReturns are accepted within 7 days.\nWe accept M-Pesa and cash on delivery.\nWe are open Monday to Saturday, 9am to 6pm."} />
        <small className="muted">One fact per sentence. Used to answer delivery, returns, payment, opening hours and location questions.</small>
      </label>
      <label>Hand over to a human when the customer mentions (comma separated)
        <input value={keywords} onChange={(e) => setKeywords(e.target.value)} />
      </label>
      <label>Purpose<textarea rows={2} value={form.purpose} onChange={(e) => set({ purpose: e.target.value })} /></label>
      <label>Extra instructions (used for phrasing when an LLM provider is enabled)
        <textarea rows={3} value={form.instructions} onChange={(e) => set({ instructions: e.target.value })} />
      </label>
      {msg && <div className={msg.ok ? "success" : "error"}>{msg.text}</div>}
      <div className="row end"><button className="btn primary">Save assistant</button></div>
    </form>
  );
}
