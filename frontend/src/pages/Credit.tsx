import { Bar, BarChart, Cell, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { download, useApi, useFilters } from "../api";
import { Badge, Ledger, Panel, State, Table, day, kes, pctTxt } from "../ui";

const BUCKET = ["#2e7d5b", "#c9a227", "#d9822b", "#c4521f", "#b3261e"];

export default function Credit() {
  const { filters } = useFilters();
  const r = useApi("/credit/receivables");
  const risk = useApi("/credit/risk");
  const c = useApi("/credit/collections");
  const d = r.data;
  return (
    <div className="page">
      <h1>Credit and collections</h1>
      <p className="sub">{d?.snapshot_date ? `Balances as at the ${day(d.snapshot_date)} snapshot. Snapshots are point-in-time and are never added together.` : "Upload an aging snapshot to see balances."}</p>
      <State loading={r.loading} error={r.error}>
        {d?.snapshot_date && (
          <>
            <Ledger kpis={[
              { key: "o", label: "Outstanding receivables", value: d.total, unit: "KES", definition: `Total of the ${day(d.snapshot_date)} snapshot.`, period: `as at ${day(d.snapshot_date)}`, comparison: d.movement ? { label: `vs ${day(d.movement.previous_snapshot)}`, change_pct: d.movement.change_pct } : null },
              { key: "v", label: "Overdue", value: d.overdue, unit: "KES", definition: `${d.overdue_share_pct}% of the outstanding balance.`, period: `as at ${day(d.snapshot_date)}`, caveat: d.note },
              { key: "p", label: "Payments received", value: c.data?.total ?? 0, unit: "KES", definition: "Payments dated in the selected period (not a collection rate).", period: "selected period", comparison: c.data ? { label: "vs previous period", change_pct: c.data.growth_pct } : null },
              { key: "u", label: "Payments not matched to an invoice", value: c.data?.customer_level_only ?? 0, unit: "KES", definition: `${c.data?.unallocated_pct ?? 0}% of payments are held at customer level.`, period: "selected period" }]} />
            <div className="grid g2">
              <Panel title="Aging distribution">
                <ResponsiveContainer width="100%" height={240}>
                  <BarChart data={d.distribution}><CartesianGrid stroke="#d6dade" vertical={false} /><XAxis dataKey="bucket" tick={{ fontSize: 11 }} /><YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `${v / 1000}k`} />
                    <Tooltip formatter={(v: number, _n, p: any) => [`KES ${kes(v)} (${p.payload.pct}%)`, "Balance"]} />
                    <Bar dataKey="amount">{d.distribution.map((_: any, i: number) => <Cell key={i} fill={BUCKET[i]} />)}</Bar></BarChart>
                </ResponsiveContainer>
              </Panel>
              <Panel title="Movement since previous snapshot" note={d.movement ? `Total changed by KES ${kes(d.movement.total_change)} (${pctTxt(d.movement.change_pct)}).` : "Only one snapshot loaded, so no comparison yet."}>
                {d.movement && <Table cols={[{ h: "Customer", k: "customer" }, { h: "Balance change", num: true, r: (x) => kes(x.total_change) }, { h: "Overdue change", num: true, r: (x) => kes(x.overdue_change) }, { h: "Status", k: "status" }]} rows={d.movement.customers.slice(0, 10)} />}
              </Panel>
            </div>
            <Panel title="Overdue customer worklist" note="Largest overdue balances first. Credit-limit utilisation shows when terms are uploaded.">
              <div className="row" style={{ marginBottom: 8 }}><button className="btn small alt" onClick={() => download("/export/overdue.csv", filters, "bulwark_overdue.csv")}>Export CSV</button></div>
              <Table cols={[{ h: "Customer", k: "customer" }, { h: "Salesperson", k: "salesperson" }, { h: "Region", k: "region" }, { h: "Balance", num: true, r: (x) => kes(x.total) },
                            { h: "Overdue", num: true, r: (x) => kes(x.overdue) }, { h: "Over 90d", num: true, r: (x) => kes(x.d90_plus) }, { h: "% overdue", num: true, r: (x) => `${x.overdue_share_pct}%` },
                            { h: "Limit used", num: true, r: (x) => (x.limit_utilisation_pct == null ? "n/a" : `${x.limit_utilisation_pct}%`) }, { h: "Promise", r: (x) => (x.promise_date ? day(x.promise_date) : "") }]} rows={d.worklist} />
            </Panel>
          </>
        )}
      </State>
      <div className="grid g2" style={{ marginTop: 16 }}>
        <Panel title="Follow-up priorities (explainable rules)" note={risk.data?.note}>
          <State loading={risk.loading} error={risk.error}>
            <Table cols={[{ h: "Tier", r: (x) => <Badge v={x.tier} /> }, { h: "Customer", r: (x) => <div>{x.customer}<ul className="reasons">{x.reasons.map((q: any, i: number) => <li key={i}>{q.text}</li>)}</ul></div> }, { h: "Overdue", num: true, r: (x) => kes(x.overdue) }]} rows={risk.data?.items || []} empty="No customers flagged." />
          </State>
        </Panel>
        <Panel title="Collections by customer and salesperson" note={c.data?.note}>
          <State loading={c.loading} error={c.error}>
            <Table cols={[{ h: "Customer", k: "name" }, { h: "Received KES", num: true, r: (x) => kes(x.amount) }, { h: "Payments", num: true, k: "payments" }]} rows={(c.data?.by_customer || []).slice(0, 8)} />
            <h2 style={{ marginTop: 14 }}>By salesperson</h2>
            <Table cols={[{ h: "Salesperson", k: "name" }, { h: "Received KES", num: true, r: (x) => kes(x.amount) }]} rows={c.data?.by_salesperson || []} />
          </State>
        </Panel>
        <Panel title="Payments not matched to an invoice" note="Add Invoice_No on the Payments template to match these.">
          <State loading={c.loading} error={c.error}>
            <Table cols={[{ h: "Date", r: (x) => day(x.date) }, { h: "Customer", k: "customer" }, { h: "Amount", num: true, r: (x) => kes(x.amount) }, { h: "Reference", k: "reference_no" }]} rows={c.data?.unallocated || []} empty="Every payment is matched to an invoice." />
          </State>
        </Panel>
        <Panel title="Exposure by salesperson and region" flat>
          <State loading={r.loading} error={r.error}>
            <Table cols={[{ h: "Salesperson", k: "name" }, { h: "Balance", num: true, r: (x) => kes(x.total) }, { h: "Overdue", num: true, r: (x) => kes(x.overdue) }]} rows={d?.exposure_by_salesperson || []} />
            <div style={{ height: 10 }} />
            <Table cols={[{ h: "Region", k: "name" }, { h: "Balance", num: true, r: (x) => kes(x.total) }, { h: "Overdue", num: true, r: (x) => kes(x.overdue) }]} rows={d?.exposure_by_region || []} />
          </State>
        </Panel>
      </div>
    </div>
  );
}
