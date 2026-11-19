import { FormEvent, useEffect, useRef, useState } from "react";
import { useNavigate, useOutletContext, useParams } from "react-router-dom";
import { api } from "../api";
import type { WorkspaceOutlet } from "../components/WorkspaceLayout";
import { timeAgo, useResource } from "../hooks";
import { useLiveEvent } from "../live";
import type { Channel, Conversation, ConversationDetail, Member, Message, SimulateResult, WaTemplate } from "../types";
import { TemplateChoice, TemplatePicker } from "../components/TemplatePicker";

const VIEWS = [
  ["all", "All open"],
  ["needs_human", "Needs human"],
  ["mine", "Assigned to me"],
  ["ai", "AI handling"],
  ["human", "Team handling"],
  ["resolved", "Resolved"],
] as const;

export function InboxPage() {
  const { base, refreshNotifications } = useOutletContext<WorkspaceOutlet>();
  const { conversationId } = useParams();
  const nav = useNavigate();
  const [view, setView] = useState<(typeof VIEWS)[number][0]>("all");
  const list = useResource<Conversation[]>(`${base}/conversations?view=${view}`);
  const [showSim, setShowSim] = useState(false);

  useLiveEvent((e) => { if (e.type === "conversation.updated" || e.type === "resync") list.reload(); });
  useEffect(() => {
    const t = setInterval(() => list.reload(), 60000); // fallback if live updates are down
    return () => clearInterval(t);
  }, [list.reload]);

  const visible = view === "all" ? list.data?.filter((c) => c.status !== "resolved") : list.data;

  return (
    <div className="inbox">
      <section className="conv-list">
        <div className="conv-list-head">
          <h2>Inbox</h2>
          <button className="btn primary small" onClick={() => setShowSim(true)}>+ Test conversation</button>
        </div>
        <div className="tabs">
          {VIEWS.map(([k, label]) => (
            <button key={k} className={view === k ? "active" : ""} onClick={() => setView(k)}>{label}</button>
          ))}
        </div>
        {list.error && <div className="error">{list.error}</div>}
        {visible?.length === 0 && <p className="muted pad">No conversations here.</p>}
        {visible?.map((c) => (
          <button key={c.id} className={`conv-item ${c.id === conversationId ? "selected" : ""}`} onClick={() => nav(`../inbox/${c.id}`, { relative: "path" })}>
            <div className="row between">
              <strong>{c.contact.name}</strong>
              <span className="muted small">{timeAgo(c.last_message_at)}</span>
            </div>
            <div className="muted small ellipsis">{c.last_message_preview || "—"}</div>
            <div className="row gap-s">
              <span className="chip">{c.channel.type}</span>
              {c.needs_human && c.status !== "resolved" && <span className="chip warn">needs human</span>}
              {c.status === "resolved" ? <span className="chip ok">resolved</span>
                : <span className="chip">{c.handled_by === "ai" ? "AI" : "team"}</span>}
              {c.assignee && <span className="chip">→ {c.assignee.full_name}</span>}
            </div>
          </button>
        ))}
      </section>

      <section className="thread-pane">
        {conversationId ? (
          <Thread key={conversationId} base={base} id={conversationId}
            onChange={() => { list.reload(); refreshNotifications(); }} />
        ) : (
          <div className="center muted">Select a conversation, or start a test conversation to try your assistant.</div>
        )}
      </section>

      {showSim && (
        <Simulator base={base} onClose={() => setShowSim(false)}
          onCreated={(id) => { setShowSim(false); list.reload(); refreshNotifications(); nav(`../inbox/${id}`, { relative: "path" }); }} />
      )}
    </div>
  );
}

function Thread({ base, id, onChange }: { base: string; id: string; onChange: () => void }) {
  const conv = useResource<ConversationDetail>(`${base}/conversations/${id}`);
  const members = useResource<Member[]>(`${base}/members`);
  useLiveEvent((e) => {
    if (e.type === "resync" || (e.type === "conversation.updated" && e.conversation_id === id)) conv.reload();
  });
  const [text, setText] = useState("");
  const [customerText, setCustomerText] = useState("");
  const [isPrivate, setIsPrivate] = useState(false);
  const [showTemplate, setShowTemplate] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  const c = conv.data;

  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [c?.messages.length]);

  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setError(null);
    try { await fn(); await conv.reload(); onChange(); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  if (conv.error) return <div className="error">{conv.error}</div>;
  if (!c) return <div className="center muted">Loading…</div>;

  const patch = (body: object) => run(() => api(`${base}/conversations/${id}`, { method: "PATCH", body }));

  function sendAgent(e: FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    run(async () => {
      await api(`${base}/conversations/${id}/messages`, { method: "POST", body: { content: text, is_private: isPrivate } });
      setText("");
    });
  }
  function sendCustomer(e: FormEvent) {
    e.preventDefault();
    if (!customerText.trim()) return;
    run(async () => {
      await api<SimulateResult>(`${base}/conversations/${id}/simulate`, { method: "POST", body: { content: customerText } });
      setCustomerText("");
    });
  }

  return (
    <div className="thread">
      <header className="thread-head">
        <div>
          <h2>{c.contact.name}</h2>
          <span className="muted small">
            {c.channel.name}{c.channel.is_mock && " (simulated)"} · {c.status} · {c.handled_by === "ai" ? "AI is replying" : "Team is replying"}
          </span>
          {c.needs_human && c.status !== "resolved" && <div className="banner warn">Needs a human: {c.handover_reason}</div>}
        </div>
        <div className="row gap-s">
          <select className="assignee" aria-label="Assign conversation" value={c.assignee_id || ""} disabled={busy}
            onChange={(e) => patch({ assignee_id: e.target.value || null })}>
            <option value="">Unassigned</option>
            {members.data?.map((m) => <option key={m.user_id} value={m.user_id}>{m.is_you ? `${m.full_name} (me)` : m.full_name}</option>)}
          </select>
          {c.handled_by === "ai"
            ? <button className="btn small" disabled={busy} onClick={() => patch({ handled_by: "human" })}>Take over</button>
            : <button className="btn small" disabled={busy} onClick={() => patch({ handled_by: "ai" })}>Hand back to AI</button>}
          {c.status === "resolved"
            ? <button className="btn small" disabled={busy} onClick={() => patch({ status: "open" })}>Reopen</button>
            : <button className="btn small primary" disabled={busy} onClick={() => patch({ status: "resolved" })}>Resolve</button>}
        </div>
      </header>

      {c.reply_window?.applies && <ReplyWindowBar window={c.reply_window} onTemplate={() => setShowTemplate(true)} />}
      {showTemplate && (
        <SendTemplate base={base} conversation={c} onClose={() => setShowTemplate(false)}
          onSent={async () => { setShowTemplate(false); await conv.reload(); onChange(); }} />
      )}

      <div className="messages">
        {c.messages.map((m) => <Bubble key={m.id} m={m} />)}
        <div ref={endRef} />
      </div>

      {error && <div className="error">{error}</div>}

      <form className="composer" onSubmit={sendAgent}>
        <textarea placeholder={isPrivate ? "Private note (only your team sees this)" : "Reply to the customer as a team member…"}
          value={text} onChange={(e) => setText(e.target.value)} rows={2}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendAgent(e); } }} />
        <div className="row between">
          <label className="inline"><input type="checkbox" checked={isPrivate} onChange={(e) => setIsPrivate(e.target.checked)} /> Private note</label>
          <button className="btn primary small" disabled={busy || !text.trim() || (!isPrivate && c.reply_window?.applies === true && !c.reply_window.open)}
            title={!isPrivate && c.reply_window?.applies && !c.reply_window.open ? "Outside WhatsApp's 24-hour window: send a template instead" : undefined}>
            {isPrivate ? "Add note" : "Send"}
          </button>
        </div>
      </form>

      {c.channel.is_mock && (
        <form className="composer sim" onSubmit={sendCustomer}>
          <div className="muted small">Test as the customer — fictional message, runs the real AI pipeline</div>
          <div className="row">
            <input placeholder="e.g. Do you have black jeans in size 28?" value={customerText} onChange={(e) => setCustomerText(e.target.value)} />
            <button className="btn small" disabled={busy || !customerText.trim()}>Send as customer</button>
          </div>
        </form>
      )}
    </div>
  );
}

function Bubble({ m }: { m: Message }) {
  if (m.message_type === "activity") return <div className="activity">{m.content} · {timeAgo(m.created_at)}</div>;
  const who = { contact: "Customer", ai: "AI assistant", agent: "Team", system: "System" }[m.sender_type];
  return (
    <div className={`bubble ${m.message_type} ${m.sender_type} ${m.is_private ? "private" : ""}`}>
      <div className="bubble-meta">{who}{m.is_private && " · private note"} · {timeAgo(m.created_at)}</div>
      <div className="bubble-text">{m.content}</div>
      {m.delivery_status && <Delivery status={m.delivery_status} error={m.delivery_error} />}
      {m.sender_type === "ai" && m.meta?.facts && m.meta.facts.length > 0 && (
        <details className="facts"><summary>Verified facts used</summary><ul>{m.meta.facts.map((f, i) => <li key={i}>{f}</li>)}</ul></details>
      )}
    </div>
  );
}

function ReplyWindowBar({ window: w, onTemplate }: { window: NonNullable<ConversationDetail["reply_window"]>; onTemplate: () => void }) {
  const hoursLeft = w.expires_at ? Math.max(0, (new Date(w.expires_at).getTime() - Date.now()) / 3600000) : 0;
  return (
    <div className={`banner window ${w.open ? "" : "closed"}`}>
      {w.open
        ? <>WhatsApp reply window open for {hoursLeft >= 1 ? `${Math.floor(hoursLeft)}h` : `${Math.ceil(hoursLeft * 60)} min`} more.</>
        : <>Outside WhatsApp's 24-hour reply window: only template messages can reach this customer.</>}
      <button className="btn small" onClick={onTemplate}>Send template</button>
    </div>
  );
}

function SendTemplate({ base, conversation, onClose, onSent }: { base: string; conversation: ConversationDetail; onClose: () => void; onSent: () => void }) {
  const templates = useResource<WaTemplate[]>(`${base}/channels/${conversation.channel.id}/templates?sendable_only=true`);
  const [choice, setChoice] = useState<TemplateChoice | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function send() {
    if (!choice?.complete) return;
    setBusy(true); setError(null);
    try {
      const m = await api<Message>(`${base}/conversations/${conversation.id}/template`, {
        method: "POST", body: { template_id: choice.template.id, parameters: choice.values },
      });
      if (m.delivery_status === "failed") setError(`Not delivered: ${m.delivery_error}`);
      else onSent();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return (
    <div className="modal-bg" onClick={onClose}>
      <div className="card modal form" onClick={(e) => e.stopPropagation()}>
        <h2>Send a WhatsApp template to {conversation.contact.name}</h2>
        {templates.data ? <TemplatePicker templates={templates.data} onChange={setChoice} /> : <p className="muted">Loading templates…</p>}
        {error && <div className="error">{error}</div>}
        <div className="row end">
          <button className="btn ghost" onClick={onClose}>Cancel</button>
          <button className="btn primary" disabled={busy || !choice?.complete} onClick={send}>{busy ? "Sending…" : "Send template"}</button>
        </div>
      </div>
    </div>
  );
}

function Delivery({ status, error }: { status: NonNullable<Message["delivery_status"]>; error: string | null }) {
  if (status === "failed") {
    return <div className="delivery failed" role="status">⚠ Not delivered{error ? `: ${error}` : ""}</div>;
  }
  const label = { sent: "Sent", delivered: "Delivered", read: "Read", played: "Played" }[status];
  return <div className="delivery" title={`WhatsApp: ${label}`}>{status === "sent" ? "✓" : "✓✓"} {label}</div>;
}

function Simulator({ base, onClose, onCreated }: { base: string; onClose: () => void; onCreated: (id: string) => void }) {
  const channels = useResource<Channel[]>(`${base}/channels`);
  const [name, setName] = useState("Test Customer");
  const [channelId, setChannelId] = useState("");
  const [content, setContent] = useState("Do you have black jeans in size 28?");
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const r = await api<SimulateResult>(`${base}/conversations/simulate`, {
        method: "POST", body: { contact_name: name, content, channel_id: channelId || undefined },
      });
      onCreated(r.conversation.id);
    } catch (err) { setError((err as Error).message); }
  }

  return (
    <div className="modal-bg" onClick={onClose}>
      <form className="card modal form" onClick={(e) => e.stopPropagation()} onSubmit={submit}>
        <h2>Start a test conversation</h2>
        <p className="muted small">Simulates a fictional customer messaging your business. No real messages are sent.</p>
        <label>Customer name<input value={name} onChange={(e) => setName(e.target.value)} required /></label>
        <label>Channel
          <select value={channelId} onChange={(e) => setChannelId(e.target.value)}>
            <option value="">Test chat (default)</option>
            {channels.data?.filter((c) => c.type !== "test" && c.status === "connected").map((c) => (
              <option key={c.id} value={c.id}>{c.name} ({c.type}, simulated)</option>
            ))}
          </select>
        </label>
        <label>First message<textarea value={content} onChange={(e) => setContent(e.target.value)} rows={3} required /></label>
        {error && <div className="error">{error}</div>}
        <div className="row end">
          <button type="button" className="btn ghost" onClick={onClose}>Cancel</button>
          <button className="btn primary">Send</button>
        </div>
      </form>
    </div>
  );
}
