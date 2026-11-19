import { useMemo, useState } from "react";
import type { WaTemplate } from "../types";

const PLACEHOLDER = /\{\{\s*([A-Za-z0-9_]+)\s*\}\}/g;

export interface TemplateChoice { template: WaTemplate; values: Record<string, string>; complete: boolean }

function fill(text: string | null, values: Record<string, string>) {
  return text ? text.replace(PLACEHOLDER, (m, k: string) => values[k]?.trim() || m) : null;
}

/** Choose an approved WhatsApp template and fill its variables, with a live preview. */
export function TemplatePicker({ templates, onChange }: { templates: WaTemplate[]; onChange: (c: TemplateChoice | null) => void }) {
  const sendable = templates.filter((t) => t.sendable);
  const [id, setId] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const t = sendable.find((x) => x.id === id) || null;

  function update(nextId: string, nextValues: Record<string, string>) {
    setId(nextId); setValues(nextValues);
    const tpl = sendable.find((x) => x.id === nextId);
    onChange(tpl ? { template: tpl, values: nextValues, complete: tpl.parameters.every((p) => nextValues[p.key]?.trim()) } : null);
  }

  const preview = useMemo(() => (t ? [fill(t.header_text, values), fill(t.body_text, values), t.footer_text].filter(Boolean).join("\n\n") : ""), [t, values]);

  if (!sendable.length) {
    return <p className="muted small">No approved templates available. An admin can sync templates on the Channels page; new templates are created and approved in Meta's WhatsApp Manager.</p>;
  }
  return (
    <div className="form" style={{ marginTop: 0 }}>
      <label>Template
        <select value={id} onChange={(e) => update(e.target.value, {})} required>
          <option value="">Choose an approved template…</option>
          {sendable.map((x) => <option key={x.id} value={x.id}>{x.name} ({x.language}, {x.category.toLowerCase()})</option>)}
        </select>
      </label>
      {t?.parameters.map((p) => (
        <label key={`${p.part}-${p.key}`}>{`{{${p.key}}}`} <span className="muted small">({p.part})</span>
          <input value={values[p.key] || ""} maxLength={1024} placeholder={p.example ? `e.g. ${p.example}` : ""}
            onChange={(e) => update(id, { ...values, [p.key]: e.target.value })} required />
        </label>
      ))}
      {t && <div className="bubble outgoing agent template-preview" aria-label="Preview"><div className="bubble-meta">Preview</div><div className="bubble-text">{preview}</div></div>}
      {t && <p className="muted small">Meta charges your WhatsApp Business account for each template message delivered ({t.category.toLowerCase()} rate).</p>}
    </div>
  );
}
