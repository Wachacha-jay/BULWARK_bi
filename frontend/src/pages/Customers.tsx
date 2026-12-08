import { useState } from "react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useApi } from "../api";
import { Badge, Empty, Panel, State, Table, day, kes, num } from "../ui";

function Profile({ id, onClose }: { id: number; onClose: () => void }) {
  const p = useApi(`/customers/${id}`);
  const d = p.data;
  return (
    <aside className="drawer" aria-label="Customer profile">
      <div className="row" style={{ justifyContent: "space-between" }}><h1>{d?.name || "Customer"}</h1><button className="btn alt small" onClick={onClose}>Close</button></div>
      <State loading={p.loading} error={p.error}>
        {d && (
          <>
            <p className="sub">{d.region || "No region assigned"} · {d.code ? `Code ${d.code}` : "No customer code"} {d.needs_review && <span className="badge b-High">possible duplicate: review</span>}</p>
            {d.opening_debt > 0 && <p className="note" style={{ color: "var(--ink)", fontWeight: 600 }}>Opening Backlog Debt: KES {kes(d.opening_debt)} (recorded at start of system usage)</p>}
            {d.terms ? <p>Credit terms: {d.terms.days} days{d.terms.limit != null && `, limit KES ${kes(d.terms.limit)}`} ({d.terms.status || "status not set"})</p> : <p className="note">No credit terms uploaded.</p>}
            {d.stats?.risk_tier && <p><Badge v={d.stats.risk_tier} /><ul className="reasons">{d.stats.risk_reasons.map((r: any, i: number) => <li key={i}>{r.text}</li>)}</ul></p>}
            <h2>Balance history (snapshots)</h2>
            {d.aging_history.length ? (
              <ResponsiveContainer width="100%" height={180}><LineChart data={d.aging_history}><CartesianGrid stroke="#d6dade" /><XAxis dataKey="snapshot" tick={{ fontSize: 11 }} /><YAxis tick={{ fontSize: 11 }} /><Tooltip /><Line dataKey="total" stroke="#2f5d7c" name="Balance" /><Line dataKey="overdue" stroke="#b3261e" name="Overdue" /></LineChart></ResponsiveContainer>
            ) : <Empty>No snapshots for this customer.</Empty>}
            <h2>Purchases</h2>
            <Table cols={[{ h: "Date", r: (x) => day(x.date) }, { h: "Product", k: "product" }, { h: "Bags", num: true, r: (x) => num(x.bags) }, { h: "Price", num: true, r: (x) => kes(x.price) },
                          { h: "Coupons", num: true, r: (x) => (x.cashback_coupons ? `${x.cashback_coupons} (-${kes(x.cashback_amount)})` : "-") },
                          { h: "VAT", num: true, r: (x) => (x.vat_amount ? kes(x.vat_amount) : "-") },
                          { h: "Total", num: true, r: (x) => kes(x.total) },
                          { h: "Prev Debt", num: true, r: (x) => (x.previous_debt ? kes(x.previous_debt) : "-") },
                          { h: "", r: (x) => (x.flagged ? "review" : "") }]} rows={[...d.sales].reverse()} />
            <h2 style={{ marginTop: 14 }}>Payments</h2>
            <Table cols={[{ h: "Date", r: (x) => day(x.date) }, { h: "Amount", num: true, r: (x) => kes(x.amount) }, { h: "Method", k: "method" }, { h: "Matching", r: (x) => (x.allocation === "invoice" ? "invoice" : "customer level") }]} rows={[...d.payments].reverse()} empty="No payments recorded." />
          </>
        )}
      </State>
    </aside>
  );
}

export default function Customers() {
  const c = useApi("/customers");
  const [sel, setSel] = useState<number | null>(null);
  const [q, setQ] = useState("");
  const items = (c.data?.items || []).filter((i: any) => i.customer.toLowerCase().includes(q.toLowerCase()));
  const s = c.data?.summary;
  return (
    <div className="page">
      <h1>Customer intelligence</h1>
      <p className="sub">Recency, frequency and risk per customer. "Inactive" and "declining" use configurable thresholds; with only a few months of history, purchase intervals are rough estimates.</p>
      {s && <div className="ledger">{[["Customers", s.customers], ["New in period", s.new], ["Repeat buyers", s.repeat], ["Inactive", s.inactive], ["Declining", s.declining]].map(([l, v]) => <div className="cell" key={String(l)}><div className="lbl">{l}</div><div className="val">{v}</div></div>)}</div>}
      <Panel>
        <input className="field" style={{ maxWidth: 320, marginBottom: 10 }} placeholder="Search customer" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search customer" />
        <State loading={c.loading} error={c.error}>
          <Table onRow={(r) => setSel(r.customer_id)} cols={[{ h: "Customer", k: "customer" }, { h: "Seg.", k: "segment" }, { h: "Region", k: "region" }, { h: "Value in period", num: true, r: (x) => kes(x.period_value) },
            { h: "Lifetime value", num: true, r: (x) => kes(x.total_value) }, { h: "Orders", num: true, k: "orders" }, { h: "Days since", num: true, k: "recency_days" }, { h: "Usual gap (d)", num: true, r: (x) => x.avg_interval_days ?? "n/a" },
            { h: "Outstanding", num: true, r: (x) => (x.outstanding == null ? "n/a" : kes(x.outstanding)) },
            { h: "Flags", r: (x) => <span className="row">{x.new_in_period && <Badge v="info" />}{x.inactive && <span className="badge b-Medium">inactive</span>}{x.declining && <span className="badge b-Medium">declining</span>}{x.overdue_for_reorder && <span className="badge b-Low">reorder due</span>}{x.risk_tier && <Badge v={x.risk_tier} />}</span> }]} rows={items} />
        </State>
      </Panel>
      {sel !== null && <Profile id={sel} onClose={() => setSel(null)} />}
    </div>
  );
}
