import { FormEvent, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { api } from "../api";
import type { WorkspaceOutlet } from "../components/WorkspaceLayout";
import { formatMoney, useResource } from "../hooks";
import { CsvImport } from "../components/CsvImport";
import { SuggestionsPanel } from "../components/SuggestionsPanel";
import type { Product, Variant } from "../types";

type Draft = {
  id?: string; name: string; description: string; category: string; price: string;
  tags: string; image_urls: string; status: Product["status"]; variants: Variant[];
};

const empty: Draft = { name: "", description: "", category: "", price: "", tags: "", image_urls: "", status: "draft", variants: [] };

function toDraft(p: Product): Draft {
  return {
    id: p.id, name: p.name, description: p.description, category: p.category, price: p.price,
    tags: p.tags.join(", "), image_urls: p.image_urls.join("\n"), status: p.status,
    variants: p.variants.map((v) => ({ ...v })),
  };
}

export function ProductsPage() {
  const { base, workspace } = useOutletContext<WorkspaceOutlet>();
  const [filter, setFilter] = useState<"" | "draft" | "approved" | "archived">("");
  const products = useResource<Product[]>(`${base}/products${filter ? `?status=${filter}` : ""}`);
  const [editing, setEditing] = useState<Draft | null>(null);
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function act(fn: () => Promise<unknown>) {
    setError(null);
    try { await fn(); await products.reload(); } catch (e) { setError((e as Error).message); }
  }

  const drafts = products.data?.filter((p) => p.status === "draft").length || 0;

  return (
    <div>
      <div className="row between">
        <h1>Product catalogue</h1>
        <div className="row gap-s">
          <button className="btn" onClick={() => act(() => api(`${base}/products/mock-import`, { method: "POST" }))}
            title="Creates fictional draft products, as if extracted from a connected channel">
            Import sample products (mock)
          </button>
          <button className="btn" onClick={() => setImporting(true)}>Import CSV</button>
          <button className="btn primary" onClick={() => setEditing({ ...empty })}>+ Add product</button>
        </div>
      </div>
      <p className="muted">The AI only uses <strong>approved</strong> products. Review drafts, complete missing details, then approve.</p>
      {drafts > 0 && !filter && <div className="banner">{drafts} product{drafts > 1 ? "s" : ""} waiting for review.</div>}
      <div className="tabs">
        {(["", "draft", "approved", "archived"] as const).map((s) => (
          <button key={s} className={filter === s ? "active" : ""} onClick={() => setFilter(s)}>{s || "All"}</button>
        ))}
      </div>
      {error && <div className="error">{error}</div>}

      <table className="table">
        <thead><tr><th>Product</th><th>Price</th><th>Stock</th><th>Status</th><th>Needs</th><th /></tr></thead>
        <tbody>
          {products.data?.map((p) => (
            <tr key={p.id}>
              <td><strong>{p.name}</strong><div className="muted small">{p.category}{p.source !== "manual" && ` · from ${p.source === "csv_import" ? "CSV" : p.source.replace("_", " ")}`}</div></td>
              <td>{formatMoney(p.price, p.currency)}</td>
              <td>{p.variants.length ? p.total_stock : <span className="muted">not tracked</span>}</td>
              <td><span className={`chip ${p.status === "approved" ? "ok" : p.status === "draft" ? "warn" : ""}`}>{p.status}</span></td>
              <td className="muted small">{p.missing_fields.join(", ") || "—"}</td>
              <td className="row gap-s end">
                {p.status === "draft" && <button className="btn small primary" onClick={() => act(() => api(`${base}/products/${p.id}/approve`, { method: "POST" }))}>Approve</button>}
                <button className="btn small" onClick={() => setEditing(toDraft(p))}>Edit</button>
                <button className="btn small ghost" onClick={() => confirm(`Delete ${p.name}?`) && act(() => api(`${base}/products/${p.id}`, { method: "DELETE" }))}>Delete</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {products.data?.length === 0 && <p className="muted">No products yet.</p>}

      <SuggestionsPanel base={base} onApplied={() => products.reload()} />

      {importing && (
        <CsvImport base={base} currency={workspace.currency} onClose={() => setImporting(false)} onDone={() => products.reload()} />
      )}

      {editing && (
        <ProductForm draft={editing} currency={workspace.currency} onClose={() => setEditing(null)}
          onSave={async (d) => {
            const body = {
              name: d.name, description: d.description, category: d.category, price: d.price, status: d.status,
              tags: d.tags.split(",").map((t) => t.trim()).filter(Boolean),
              image_urls: d.image_urls.split(/\s+/).map((t) => t.trim()).filter(Boolean),
              variants: d.variants.map((v) => ({
                id: v.id, color: v.color || null, size: v.size || null, sku: v.sku || null,
                stock_quantity: Number(v.stock_quantity) || 0, price_override: v.price_override || null,
              })),
            };
            await api(d.id ? `${base}/products/${d.id}` : `${base}/products`, { method: d.id ? "PATCH" : "POST", body });
            setEditing(null);
            await products.reload();
          }} />
      )}
    </div>
  );
}

function ProductForm({ draft, currency, onClose, onSave }: {
  draft: Draft; currency: string; onClose: () => void; onSave: (d: Draft) => Promise<void>;
}) {
  const [d, setD] = useState<Draft>(draft);
  const [error, setError] = useState<string | null>(null);
  const setV = (i: number, patch: Partial<Variant>) =>
    setD({ ...d, variants: d.variants.map((v, j) => (j === i ? { ...v, ...patch } : v)) });

  async function submit(e: FormEvent) {
    e.preventDefault();
    try { await onSave(d); } catch (err) { setError((err as Error).message); }
  }

  return (
    <div className="modal-bg" onClick={onClose}>
      <form className="card modal wide form" onClick={(e) => e.stopPropagation()} onSubmit={submit}>
        <h2>{d.id ? "Edit product" : "Add product"}</h2>
        <div className="row">
          <label className="grow">Name<input value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} required /></label>
          <label>Price ({currency})<input type="number" min="0" step="0.01" value={d.price} onChange={(e) => setD({ ...d, price: e.target.value })} required /></label>
        </div>
        <div className="row">
          <label className="grow">Category<input value={d.category} onChange={(e) => setD({ ...d, category: e.target.value })} placeholder="e.g. Jeans" /></label>
          <label className="grow">Tags (comma separated)<input value={d.tags} onChange={(e) => setD({ ...d, tags: e.target.value })} placeholder="denim, slim fit" /></label>
          <label>Status
            <select value={d.status} onChange={(e) => setD({ ...d, status: e.target.value as Draft["status"] })}>
              <option value="draft">Draft</option><option value="approved">Approved</option><option value="archived">Archived</option>
            </select>
          </label>
        </div>
        <label>Description<textarea rows={2} value={d.description} onChange={(e) => setD({ ...d, description: e.target.value })} /></label>
        <label>Image URLs (one per line)<textarea rows={2} value={d.image_urls} onChange={(e) => setD({ ...d, image_urls: e.target.value })} /></label>

        <h3>Variants & stock</h3>
        <p className="muted small">The AI only says an item is available when a matching variant has stock above 0.</p>
        {d.variants.map((v, i) => (
          <div key={v.id || i} className="row variant-row">
            <input placeholder="Colour" value={v.color || ""} onChange={(e) => setV(i, { color: e.target.value })} />
            <input placeholder="Size" value={v.size || ""} onChange={(e) => setV(i, { size: e.target.value })} />
            <input type="number" min="0" placeholder="Stock" value={v.stock_quantity} onChange={(e) => setV(i, { stock_quantity: Number(e.target.value) })} />
            <input placeholder="SKU" value={v.sku || ""} onChange={(e) => setV(i, { sku: e.target.value })} />
            <button type="button" className="btn ghost small" onClick={() => setD({ ...d, variants: d.variants.filter((_, j) => j !== i) })}>✕</button>
          </div>
        ))}
        <button type="button" className="btn small" onClick={() => setD({ ...d, variants: [...d.variants, { color: "", size: "", stock_quantity: 0 }] })}>+ Add variant</button>
        {error && <div className="error">{error}</div>}
        <div className="row end">
          <button type="button" className="btn ghost" onClick={onClose}>Cancel</button>
          <button className="btn primary">Save</button>
        </div>
      </form>
    </div>
  );
}
