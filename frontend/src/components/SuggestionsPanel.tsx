import { useState } from "react";
import { api } from "../api";
import { useResource } from "../hooks";
import type { Suggestion } from "../types";

const FIELD_LABEL = { category: "Category", tags: "Add search words", description: "Description" } as const;
const SOURCE_LABEL = { rules: null, customer_requests: "from customer requests", llm: "AI-drafted" } as const;

export function SuggestionsPanel({ base, onApplied }: { base: string; onApplied: () => void }) {
  const list = useResource<Suggestion[]>(`${base}/products/suggestions`);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  async function generate() {
    setBusy(true); setMsg(null);
    try {
      const r = await api<{ total: number }>(`${base}/products/suggestions/generate`, { method: "POST" });
      await list.reload();
      setMsg({ ok: true, text: r.total ? `${r.total} suggestion${r.total === 1 ? "" : "s"} ready for review.` : "No new suggestions: your catalogue looks complete." });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    finally { setBusy(false); }
  }

  const items = list.data || [];
  const byProduct = items.reduce<Record<string, Suggestion[]>>((acc, s) => { (acc[s.product_name] ||= []).push(s); return acc; }, {});

  return (
    <section className="card form">
      <div className="row between">
        <h2>Suggestions {items.length > 0 && <span className="badge">{items.length}</span>}</h2>
        <button className="btn small" disabled={busy} onClick={generate}>{busy ? "Looking…" : "Find suggestions"}</button>
      </div>
      <p className="muted small">
        Ideas to complete products and help customers find them, including words customers actually used that your
        assistant couldn't match. Nothing changes until you accept it. Prices, stock, colours and sizes are never suggested.
      </p>
      {msg && <div className={msg.ok ? "success" : "error"}>{msg.text}</div>}
      {Object.entries(byProduct).map(([name, ss]) => (
        <div key={name} className="sugg-product">
          <h3>{name}</h3>
          {ss.map((s) => <SuggestionRow key={s.id} s={s} base={base} onDone={async () => { await list.reload(); onApplied(); }} />)}
        </div>
      ))}
    </section>
  );
}

function SuggestionRow({ s, base, onDone }: { s: Suggestion; base: string; onDone: () => void }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(typeof s.value === "string" ? s.value : "");
  const [tags, setTags] = useState<string[]>(Array.isArray(s.value) ? s.value : []);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function decide(action: "accept" | "dismiss", value?: string | string[]) {
    setBusy(true); setError(null);
    try {
      await api(`${base}/products/suggestions/${s.id}/${action}`, { method: "POST", body: action === "accept" ? { value: value ?? null } : undefined });
      onDone();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  const source = SOURCE_LABEL[s.source];
  const changed = s.field === "tags" ? JSON.stringify(tags) !== JSON.stringify(s.value) : text !== s.value;
  return (
    <div className="sugg">
      <div className="row between">
        <strong>{FIELD_LABEL[s.field]}</strong>
        {source && <span className="chip">{source}</span>}
      </div>
      {s.field === "tags" ? (
        <div className="row gap-s">
          {tags.map((t) => (
            <span key={t} className="chip tag">{t}
              <button type="button" aria-label={`Remove ${t}`} onClick={() => setTags(tags.filter((x) => x !== t))}>×</button>
            </span>
          ))}
          {tags.length === 0 && <span className="muted small">All words removed</span>}
        </div>
      ) : editing ? (
        s.field === "description"
          ? <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} maxLength={5000} />
          : <input value={text} onChange={(e) => setText(e.target.value)} maxLength={100} />
      ) : (
        <div className="sugg-value">{s.value as string}</div>
      )}
      <div className="muted small">{s.reason}</div>
      {error && <div className="error">{error}</div>}
      <div className="row end gap-s">
        <button className="btn small ghost" disabled={busy} onClick={() => decide("dismiss")}>Dismiss</button>
        {s.field !== "tags" && !editing && <button className="btn small" disabled={busy} onClick={() => setEditing(true)}>Edit</button>}
        <button className="btn small primary" disabled={busy || (s.field === "tags" ? tags.length === 0 : !text.trim())}
          onClick={() => decide("accept", changed ? (s.field === "tags" ? tags : text) : undefined)}>
          {changed ? "Accept edited" : "Accept"}
        </button>
      </div>
    </div>
  );
}
