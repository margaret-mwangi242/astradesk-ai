import { Link, useOutletContext } from "react-router-dom";
import type { WorkspaceOutlet } from "../components/WorkspaceLayout";
import { useResource, timeAgo } from "../hooks";
import { useLiveEvent } from "../live";
import { SummaryCard } from "../components/SummaryCard";
import type { Insights, Notification } from "../types";

export function OverviewPage() {
  const { workspace, base } = useOutletContext<WorkspaceOutlet>();
  const { data, reload } = useResource<Insights>(`${base}/insights?days=30`);
  const notes = useResource<Notification[]>(`${base}/notifications`);
  useLiveEvent(() => { reload(); notes.reload(); }, 2000);
  if (!data) return <p className="muted">Loading insights…</p>;
  const c = data.conversations;
  const frt = data.avg_first_response_seconds;

  return (
    <div>
      <h1>{workspace.name}</h1>
      <p className="muted">Last {data.period_days} days</p>
      <SummaryCard base={base} dailyEnabled={workspace.daily_summary_enabled} weeklyEnabled={workspace.weekly_report_enabled} />
      <div className="stats">
        <Stat label="Conversations" value={c.total} />
        <Stat label="Handled by AI" value={c.handled_by_ai} />
        <Stat label="Need a human" value={c.needs_human} tone={c.needs_human ? "warn" : undefined} />
        <Stat label="Resolved" value={c.resolved} />
        <Stat label="Avg first response" value={frt === null ? "—" : frt < 60 ? `${frt.toFixed(1)}s` : `${(frt / 60).toFixed(1)}m`} />
      </div>
      <div className="two-col">
        <section className="card">
          <h2>Most requested products</h2>
          <List rows={data.top_requested_products.map((r) => [r.name, r.count])} empty="No product questions yet." />
        </section>
        <section className="card">
          <h2>Wanted but out of stock</h2>
          <p className="muted small">Restock candidates — customers asked, nothing was available.</p>
          <List rows={data.out_of_stock_demand.map((r) => [r.name, r.count])} empty="No unmet demand recorded." />
        </section>
        <section className="card">
          <h2>Requests not in your catalogue</h2>
          <List rows={data.unmatched_requests.map((r) => [r.text, timeAgo(r.at)])} empty="Nothing unmatched." />
        </section>
        <section className="card">
          <h2>Recent alerts</h2>
          {notes.data?.length ? (
            <ul className="list">
              {notes.data.slice(0, 8).map((n) => (
                <li key={n.id}>
                  {n.conversation_id ? <Link to={`inbox/${n.conversation_id}`}>{n.title}</Link> : n.title}
                  <span className="muted small"> · {timeAgo(n.created_at)}</span>
                </li>
              ))}
            </ul>
          ) : <p className="muted">No alerts.</p>}
        </section>
      </div>
      <section className="card">
        <h2>Message activity</h2>
        <p>{data.messages.from_customers} customer messages · {data.messages.ai_replies} AI replies · {data.messages.agent_replies} team replies</p>
        {data.intents.length > 0 && <p className="muted small">Topics: {data.intents.map((i) => `${i.intent.replace(/_/g, " ")} (${i.count})`).join(", ")}</p>}
      </section>
    </div>
  );
}

function Stat({ label, value, tone }: { label: string; value: number | string; tone?: "warn" }) {
  return <div className={`card stat ${tone || ""}`}><div className="stat-value">{value}</div><div className="muted small">{label}</div></div>;
}

function List({ rows, empty }: { rows: [string, number | string][]; empty: string }) {
  if (!rows.length) return <p className="muted">{empty}</p>;
  return <ul className="list">{rows.map(([a, b], i) => <li key={i}><span>{a}</span><span className="muted">{b}</span></li>)}</ul>;
}
