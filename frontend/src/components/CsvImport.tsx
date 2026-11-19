import { FormEvent, useState } from "react";
import { api } from "../api";

interface ImportItem { action: "create" | "update" | "skip"; name: string; price: string; category: string; variants: number; total_stock: number; rows: number[] }
interface ImportResult {
  dry_run: boolean; counts: { create: number; update: number; skip: number }; items: ImportItem[];
  errors: { row: number; message: string }[]; warnings: { row: number; message: string }[];
  columns: string[]; ignored_columns: string[];
}

const TEMPLATE = [
  "name,price,description,category,tags,image_urls,color,size,stock,sku,variant_price",
  'Black Skinny Jeans,1500,Stretch denim,Jeans,"denim, jeans",https://example.com/jeans.jpg,Black,28,4,BSJ-28,',
  "Black Skinny Jeans,1500,,,,,Black,30,2,BSJ-30,",
  "Leather Handbag,3500,Brown leather bag,Bags,bag,,Brown,,2,LH-01,",
].join("\n") + "\n";

function downloadTemplate() {
  const url = URL.createObjectURL(new Blob([TEMPLATE], { type: "text/csv" }));
  const a = document.createElement("a");
  a.href = url; a.download = "astradesk-products-template.csv"; a.click();
  URL.revokeObjectURL(url);
}

export function CsvImport({ base, currency, onClose, onDone }: { base: string; currency: string; onClose: () => void; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<"skip" | "update">("skip");
  const [preview, setPreview] = useState<ImportResult | null>(null);
  const [done, setDone] = useState<ImportResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function send(dryRun: boolean) {
    if (!file) return;
    setBusy(true); setError(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const r = await api<ImportResult>(`${base}/products/import?dry_run=${dryRun}&on_duplicate=${mode}`, { method: "POST", form });
      if (dryRun) setPreview(r); else { setDone(r); onDone(); }
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  function submitPreview(e: FormEvent) { e.preventDefault(); send(true); }
  const toWrite = preview ? preview.counts.create + preview.counts.update : 0;

  return (
    <div className="modal-bg" onClick={onClose}>
      <div className="card modal wide form" onClick={(e) => e.stopPropagation()}>
        <h2>Import products from CSV</h2>
        {done ? (
          <>
            <div className="success">
              Imported: {done.counts.create} new product{done.counts.create === 1 ? "" : "s"} (as drafts)
              {done.counts.update > 0 && `, ${done.counts.update} updated`}{done.counts.skip > 0 && `, ${done.counts.skip} skipped`}.
            </div>
            {done.counts.create > 0 && <p className="muted">Review the new drafts and approve them so your assistant can use them.</p>}
            <div className="row end"><button className="btn primary" onClick={onClose}>Done</button></div>
          </>
        ) : (
          <form className="form" style={{ marginTop: 0 }} onSubmit={submitPreview}>
            <p className="muted small">
              One row per variant (size/colour). Rows with the same name become one product. Required columns: <code>name</code>, <code>price</code> (in {currency}).
              Optional: description, category, tags, image_urls, color, size, stock, sku, variant_price.{" "}
              <button type="button" className="btn small ghost" onClick={downloadTemplate}>Download template</button>
            </p>
            <label>CSV file<input type="file" accept=".csv,text/csv" onChange={(e) => { setFile(e.target.files?.[0] || null); setPreview(null); }} required /></label>
            <label>If a product with the same name already exists
              <select value={mode} onChange={(e) => { setMode(e.target.value as "skip" | "update"); setPreview(null); }}>
                <option value="skip">Skip it (keep what's in AstraDesk)</option>
                <option value="update">Update its price, details and stock from the file</option>
              </select>
            </label>
            {error && <div className="error">{error}</div>}
            {!preview && <div className="row end"><button className="btn ghost" type="button" onClick={onClose}>Cancel</button><button className="btn primary" disabled={!file || busy}>{busy ? "Checking…" : "Preview"}</button></div>}
          </form>
        )}

        {preview && !done && (
          <>
            <div className="banner">
              {preview.counts.create} new (will be drafts) · {preview.counts.update} to update · {preview.counts.skip} skipped
              {preview.errors.length > 0 && <> · <strong>{preview.errors.length} row{preview.errors.length > 1 ? "s" : ""} with errors (not imported)</strong></>}
            </div>
            {preview.ignored_columns.length > 0 && <p className="muted small">Ignored columns: {preview.ignored_columns.join(", ")}</p>}
            {preview.errors.length > 0 && (
              <ul className="list small">
                {preview.errors.slice(0, 20).map((e, i) => <li key={i}><span>Row {e.row}: {e.message}</span></li>)}
              </ul>
            )}
            {preview.warnings.length > 0 && (
              <details><summary className="small">{preview.warnings.length} warning{preview.warnings.length > 1 ? "s" : ""}</summary>
                <ul className="list small">{preview.warnings.slice(0, 20).map((w, i) => <li key={i}><span>Row {w.row}: {w.message}</span></li>)}</ul>
              </details>
            )}
            <div style={{ maxHeight: 260, overflow: "auto" }}>
              <table className="table">
                <thead><tr><th>Product</th><th>Price</th><th>Variants</th><th>Stock</th><th>Action</th></tr></thead>
                <tbody>
                  {preview.items.map((it, i) => (
                    <tr key={i}>
                      <td>{it.name}<div className="muted small">{it.category}</div></td>
                      <td>{it.price}</td><td>{it.variants}</td><td>{it.total_stock}</td>
                      <td><span className={`chip ${it.action === "create" ? "ok" : it.action === "update" ? "warn" : ""}`}>{it.action}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="row end">
              <button className="btn ghost" onClick={() => setPreview(null)}>Back</button>
              <button className="btn primary" disabled={busy || toWrite === 0} onClick={() => send(false)}>
                {busy ? "Importing…" : `Import ${toWrite} product${toWrite === 1 ? "" : "s"}`}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
