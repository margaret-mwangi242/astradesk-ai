import { useState } from "react";
import { useResource } from "../hooks";
import { useLiveEvent } from "../live";
import type { DailySummary } from "../types";

type Period = "day" | "week";

const fmtDay = (iso: string, opts: Intl.DateTimeFormatOptions) => new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, opts);
const dayLabel = (iso: string) => fmtDay(iso, { weekday: "short", day: "numeric", month: "short" });
const weekLabel = (s: DailySummary) => `${fmtDay(s.day, { day: "numeric", month: "short" })} – ${fmtDay(s.end_day, { day: "numeric", month: "short" })}`;

export function SummaryCard({ base, dailyEnabled = true, weeklyEnabled = true }: { base: string; dailyEnabled?: boolean; weeklyEnabled?: boolean }) {
  const [period, setPeriod] = useState<Period>("day");
  const [selected, setSelected] = useState("current");
  const stored = useResource<DailySummary[]>(`${base}/summaries?period=${period}&limit=${period === "day" ? 14 : 8}`);
  const path = period === "day"
    ? `${base}/summaries/${selected === "current" ? "today" : selected}`
    : `${base}/summaries/week/${selected}`;
  const current = useResource<DailySummary>(path);
  useLiveEvent((e) => {
    if (selected === "current") current.reload();
    if (e.type === "notification.created" || e.type === "resync") stored.reload();
  }, 3000);
  const d = current.data;

  function switchPeriod(p: Period) { setPeriod(p); setSelected("current"); }

  return (
    <section className="card summary">
      <div className="row between">
        <h2>{period === "day" ? "Daily summary" : "Weekly report"}</h2>
        <div className="row gap-s">
          <div className="tabs" role="tablist" aria-label="Summary period" style={{ margin: 0 }}>
            <button role="tab" aria-selected={period === "day"} className={period === "day" ? "active" : ""} onClick={() => switchPeriod("day")}>Daily</button>
            <button role="tab" aria-selected={period === "week"} className={period === "week" ? "active" : ""} onClick={() => switchPeriod("week")}>Weekly</button>
          </div>
          <select value={selected} onChange={(e) => setSelected(e.target.value)} aria-label="Choose period" className="assignee">
            <option value="current">{period === "day" ? "Today so far" : "This week so far"}</option>
            {stored.data?.map((s) => <option key={s.day} value={s.day}>{period === "day" ? dayLabel(s.day) : weekLabel(s)}</option>)}
          </select>
        </div>
      </div>
      {current.error && <div className="error">{current.error}</div>}
      {d && (
        <>
          <p className="muted small">
            {d.period === "week" && `${weekLabel(d)} · `}
            {d.partial ? "Live, updates as messages arrive" : d.snapshot ? `Saved at the end of the ${d.period}` : "Calculated now"} · {d.timezone}
          </p>
          <ul className="highlights">{d.highlights.map((h, i) => <li key={i}>{h}</li>)}</ul>
          {d.daily_breakdown && <WeekBars data={d.daily_breakdown} />}
          <div className="mini-stats">
            <span><strong>{d.new_conversations}</strong> conversations</span>
            <span><strong>{d.ai_replies}</strong> AI replies</span>
            <span><strong>{d.team_replies}</strong> team replies</span>
            <span><strong>{d.handovers}</strong> handovers</span>
            {d.avg_first_response_seconds !== null && <span><strong>{d.avg_first_response_seconds}s</strong> avg first response</span>}
          </div>
        </>
      )}
      {((period === "day" && !dailyEnabled) || (period === "week" && !weeklyEnabled)) && (
        <p className="muted small">Automatic {period === "day" ? "daily summaries" : "weekly reports"} are switched off in Settings; nothing new is being saved.</p>
      )}
      {stored.data?.length === 0 && (period === "day" ? dailyEnabled : weeklyEnabled) && (
        <p className="muted small">
          {period === "day"
            ? "Past days are saved automatically after midnight."
            : "Each week (Monday–Sunday) is saved automatically early on Monday."} ({d?.timezone || "workspace timezone"})
        </p>
      )}
    </section>
  );
}

/** Single-series bar strip: new conversations per day of the week. */
function WeekBars({ data }: { data: { day: string; new_conversations: number }[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(1, ...data.map((x) => x.new_conversations));
  const peak = data.reduce((best, x, i) => (x.new_conversations > data[best].new_conversations ? i : best), 0);
  return (
    <figure className="weekbars">
      <figcaption className="muted small">New conversations per day</figcaption>
      <div className="weekbars-plot" onMouseLeave={() => setHover(null)}>
        {data.map((x, i) => {
          const h = (x.new_conversations / max) * 100;
          const name = fmtDay(x.day, { weekday: "long", day: "numeric", month: "short" });
          return (
            <div key={x.day} className="weekbars-col" tabIndex={0} aria-label={`${name}: ${x.new_conversations}`}
              onMouseEnter={() => setHover(i)} onFocus={() => setHover(i)} onBlur={() => setHover(null)}>
              {(i === peak && x.new_conversations > 0) && hover !== i && <span className="weekbars-label">{x.new_conversations}</span>}
              {hover === i && <span className="weekbars-tip" role="tooltip">{name}<br /><strong>{x.new_conversations}</strong> new</span>}
              <div className="weekbars-bar" style={{ height: `${h}%` }} />
            </div>
          );
        })}
      </div>
      <div className="weekbars-axis">
        {data.map((x) => <span key={x.day}>{fmtDay(x.day, { weekday: "short" })}</span>)}
      </div>
      <table className="sr-only">
        <caption>New conversations per day</caption>
        <thead><tr><th>Day</th><th>New conversations</th></tr></thead>
        <tbody>{data.map((x) => <tr key={x.day}><td>{dayLabel(x.day)}</td><td>{x.new_conversations}</td></tr>)}</tbody>
      </table>
    </figure>
  );
}
