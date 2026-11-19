import { useState } from "react";
import { useResource } from "../hooks";
import { useLiveEvent } from "../live";
import type { DailySummary } from "../types";

function label(day: string) {
  return new Date(`${day}T12:00:00`).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
}

export function DailySummaryCard({ base }: { base: string }) {
  const stored = useResource<DailySummary[]>(`${base}/summaries?limit=14`);
  const [selected, setSelected] = useState("today");
  const current = useResource<DailySummary>(`${base}/summaries/${selected}`);
  useLiveEvent((e) => {
    if (selected === "today") current.reload();
    if (e.type === "notification.created" || e.type === "resync") stored.reload();
  }, 3000);
  const d = current.data;

  return (
    <section className="card summary">
      <div className="row between">
        <h2>Daily summary</h2>
        <select value={selected} onChange={(e) => setSelected(e.target.value)} aria-label="Choose day" className="assignee">
          <option value="today">Today so far</option>
          {stored.data?.map((s) => <option key={s.day} value={s.day}>{label(s.day)}</option>)}
        </select>
      </div>
      {current.error && <div className="error">{current.error}</div>}
      {d && (
        <>
          <p className="muted small">
            {d.partial ? "Live, updates as messages arrive" : d.snapshot ? "Saved at the end of the day" : "Calculated now"} · {d.timezone}
          </p>
          <ul className="highlights">{d.highlights.map((h, i) => <li key={i}>{h}</li>)}</ul>
          <div className="mini-stats">
            <span><strong>{d.new_conversations}</strong> conversations</span>
            <span><strong>{d.ai_replies}</strong> AI replies</span>
            <span><strong>{d.team_replies}</strong> team replies</span>
            <span><strong>{d.handovers}</strong> handovers</span>
            {d.avg_first_response_seconds !== null && <span><strong>{d.avg_first_response_seconds}s</strong> first response</span>}
          </div>
        </>
      )}
      {!stored.data?.length && <p className="muted small">Past days appear here automatically after midnight ({d?.timezone || "workspace timezone"}).</p>}
    </section>
  );
}
