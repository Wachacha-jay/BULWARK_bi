import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useApi } from "../api";
import { Badge, COLORS, Ledger, Panel, Share, State, Table, day, kes } from "../ui";

function Top({ title, items }: { title: string; items: any[] }) {
  return (
    <Panel title={title} flat>
      <Table cols={[{ h: "Name", k: "name" }, { h: "KES", num: true, r: (r) => kes(r.value) }, { h: "Share", r: (r) => <Share pct={r.share_pct} /> }]} rows={items} />
    </Panel>
  );
}

export default function Executive() {
  const ex = useApi("/dashboard/executive");
  const trend = useApi("/sales/trend", { grain: "day" });
  const d = ex.data;
  return (
    <div className="page">
      <h1>Executive overview</h1>
      <p className="sub">{d ? `Period ${day(d.period.from)} to ${day(d.period.to)}, compared with ${d.period.previous}. Last successful refresh: ${d.last_refresh ? day(d.last_refresh) : "no data committed yet"}.` : "Sales, collections, receivables and costs at a glance."}</p>
      <State loading={ex.loading} error={ex.error}>
        {d && (
          <>
            <Ledger kpis={d.kpis} />
            <div className="grid g2">
              <Panel title="Daily sales value">
                <State loading={trend.loading} error={trend.error}>
                  <ResponsiveContainer width="100%" height={240}>
                    <LineChart data={trend.data?.series || []}>
                      <CartesianGrid stroke="#d6dade" vertical={false} /><XAxis dataKey="period" tick={{ fontSize: 11 }} /><YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `${v / 1000}k`} />
                      <Tooltip formatter={(v: number) => `KES ${kes(v)}`} /><Line dataKey="value" stroke={COLORS.Economy} strokeWidth={2} dot={false} />
                    </LineChart>
                  </ResponsiveContainer>
                </State>
              </Panel>
              <Panel title="Economy vs Premium" note="Share of bags and of value in the period. Premium carries a higher price per bag.">
                <ResponsiveContainer width="100%" height={240}>
                  <BarChart data={d.mix} layout="vertical" margin={{ left: 20 }}>
                    <CartesianGrid stroke="#d6dade" horizontal={false} /><XAxis type="number" unit="%" domain={[0, 100]} tick={{ fontSize: 11 }} /><YAxis dataKey="product" type="category" width={70} />
                    <Tooltip /><Bar dataKey="share_bags" name="% of bags" fill={COLORS.Economy} /><Bar dataKey="share_value" name="% of value" fill={COLORS.Premium} />
                  </BarChart>
                </ResponsiveContainer>
              </Panel>
            </div>
            <div className="grid g3">
              <Top title="Top customers" items={d.top_customers} /><Top title="Top salespeople" items={d.top_salespeople} /><Top title="Top regions" items={d.top_regions} />
            </div>
            <div className="grid g2">
              <Panel title="Significant exceptions" note="Open issues across all uploads. Resolve them in Data quality.">
                <div className="row">{Object.keys(d.open_issues).length ? Object.entries(d.open_issues).map(([k, v]) => <span key={k}><Badge v={k} /> {String(v)}</span>) : "None open."}</div>
                <p><Link to="/data">Open the exception workbench</Link></p>
              </Panel>
              <Panel title="Priority management actions">
                {d.recommendations.length ? (
                  <Table cols={[{ h: "Priority", r: (r) => <Badge v={r.priority} /> }, { h: "Action needed", r: (r) => `${r.title}` }]} rows={d.recommendations} />
                ) : <p>No open recommendations.</p>}
                <p><Link to="/actions">All recommendations</Link></p>
              </Panel>
            </div>
          </>
        )}
      </State>
    </div>
  );
}
