import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useApi } from "../api";
import { Badge, COLORS, Ledger, Panel, State, Table, day, kes, pctTxt } from "../ui";

export default function Expenses() {
  const e = useApi("/expenses/summary");
  const [t, setT] = useState("");
  const lines = useApi("/expenses/lines", { treatment: t, size: 30 });
  const d = e.data;
  return (
    <div className="page">
      <h1>Expense and cost control <span className="badge b-Medium">Partial cost view</span></h1>
      <p className="sub">{d?.note}</p>
      <State loading={e.loading} error={e.error}>
        {d && (
          <>
            <Ledger kpis={[
              { key: "e", label: "Operating expenses", value: d.expenses, unit: "KES", definition: "Records treated as operating expenses.", period: "selected period", comparison: { label: "vs previous period", change_pct: d.growth_pct } },
              { key: "p", label: "Raw-material purchases", value: d.purchases, unit: "KES", definition: "Inventory/production inputs, tracked separately.", period: "selected period" },
              { key: "r", label: "Expense-to-sales", value: d.expense_to_sales_pct ?? 0, unit: "%", definition: "Operating expenses ÷ gross sales value (partial; not a margin).", period: "selected period" },
              { key: "b", label: "Operating expense per bag", value: d.expense_per_bag ?? 0, unit: "KES", definition: "Operating expenses ÷ bags sold in the period (no allocation rules beyond this).", period: "selected period" },
              { key: "u", label: "Unclassified records", value: d.unclassified, unit: "KES", definition: "Record types with no configured treatment; Finance should classify.", period: "selected period", caveat: d.date_flagged ? `${d.date_flagged} record(s) carry corrected-date flags.` : undefined }]} />
            <div className="grid g2">
              <Panel title="Weekly spend: expenses vs purchases">
                <ResponsiveContainer width="100%" height={240}><BarChart data={d.trend}><CartesianGrid stroke="#d6dade" vertical={false} /><XAxis dataKey="week" tick={{ fontSize: 11 }} /><YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `${v / 1000}k`} />
                  <Tooltip formatter={(v: number) => `KES ${kes(v)}`} /><Legend /><Bar dataKey="expenses" stackId="a" fill={COLORS.Economy} name="Operating expenses" /><Bar dataKey="purchases" stackId="a" fill={COLORS.Premium} name="Purchases" /></BarChart></ResponsiveContainer>
              </Panel>
              <Panel title="By category (operating expenses)">
                <Table cols={[{ h: "Category", k: "name" }, { h: "KES", num: true, r: (x) => kes(x.amount) }]} rows={d.by_category} />
              </Panel>
              <Panel title="Cost centres" flat><Table cols={[{ h: "Cost centre", k: "name" }, { h: "KES", num: true, r: (x) => kes(x.amount) }]} rows={d.by_cost_centre} /></Panel>
              <Panel title="Unusual movements" note={`${d.missing_reference} record(s) at or above the documentation threshold have no reference number.`} flat>
                <Table cols={[{ h: "Category", k: "category" }, { h: "Now", num: true, r: (x) => kes(x.current) }, { h: "Before", num: true, r: (x) => kes(x.previous) }, { h: "Change", num: true, r: (x) => pctTxt(x.change_pct) }]} rows={d.spikes} empty="No category spikes versus the previous period." />
              </Panel>
            </div>
          </>
        )}
      </State>
      <Panel title="Records">
        <div className="row" style={{ marginBottom: 8 }}>{[["", "All"], ["expense", "Expenses"], ["inventory_purchase", "Purchases"], ["review", "Needs classification"]].map(([v, l]) => <button key={v} className={`btn small ${t === v ? "" : "alt"}`} onClick={() => setT(v)}>{l}</button>)}</div>
        <State loading={lines.loading} error={lines.error}>
          <Table cols={[{ h: "Date", r: (x) => day(x.expense_date) }, { h: "Cost centre", k: "cost_centre" }, { h: "Type", k: "record_type" }, { h: "Category", k: "category" }, { h: "Description", k: "description" },
                        { h: "Treatment", r: (x) => <Badge v={x.treatment === "expense" ? "ok" : x.treatment === "review" ? "Medium" : "info"} /> }, { h: "Amount", num: true, r: (x) => kes(x.amount) }, { h: "Note", r: (x) => x.date_note || (x.flagged ? "review" : "") }]} rows={lines.data?.items || []} />
        </State>
      </Panel>
    </div>
  );
}
