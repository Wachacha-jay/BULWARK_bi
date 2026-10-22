import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useApi } from "../api";
import { COLORS, Panel, Share, State, Table, kes, num, pctTxt } from "../ui";

export default function Regions() {
  const r = useApi("/regions");
  const d = r.data;
  return (
    <div className="page">
      <h1>Regional and market expansion</h1>
      <p className="sub">{d?.note}</p>
      <State loading={r.loading} error={r.error}>
        {d && (
          <>
            <Panel title="Sales vs collections vs outstanding by region">
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={d.items}><CartesianGrid stroke="#d6dade" vertical={false} /><XAxis dataKey="region" tick={{ fontSize: 11 }} /><YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `${v / 1000}k`} />
                  <Tooltip formatter={(v: number) => `KES ${kes(v)}`} /><Legend /><Bar dataKey="sales" fill={COLORS.Economy} name="Sales" /><Bar dataKey="collections" fill={COLORS.ok} name="Payments received" /><Bar dataKey="overdue" fill={COLORS.risk} name="Overdue" /></BarChart>
              </ResponsiveContainer>
            </Panel>
            <div style={{ height: 16 }} />
            <Panel title="Regional scorecard" note={`Data confidence: ${Math.round(d.data_confidence * 100)}% of sales value carries a region. Indicative score only; components with no data are excluded and listed.`}>
              <Table cols={[{ h: "Region", k: "region" }, { h: "Sales", num: true, r: (x) => kes(x.sales) }, { h: "Growth", num: true, r: (x) => pctTxt(x.sales_growth_pct) }, { h: "Economy %", num: true, k: "economy_pct" },
                { h: "Customers", num: true, k: "customers" }, { h: "Top customer %", num: true, k: "top_customer_share_pct" }, { h: "Outstanding", num: true, r: (x) => kes(x.outstanding) },
                { h: "% overdue", num: true, r: (x) => (x.overdue_share_pct == null ? "n/a" : `${x.overdue_share_pct}%`) }, { h: "Attributed costs", num: true, r: (x) => (x.attributed_expenses ? kes(x.attributed_expenses) : "none") },
                { h: "Score", r: (x) => (x.scorecard.score == null ? "n/a" : <div style={{ minWidth: 90 }}>{x.scorecard.score}<Share pct={x.scorecard.score} /></div>) },
                { h: "Missing inputs", r: (x) => x.scorecard.missing_inputs.join(", ") || "none" }]} rows={d.items} />
            </Panel>
          </>
        )}
      </State>
    </div>
  );
}
