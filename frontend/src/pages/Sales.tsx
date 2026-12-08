import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { download, useApi, useFilters } from "../api";
import { COLORS, Panel, Share, State, Table, kes, num, pctTxt } from "../ui";

function Breakdown({ dim, title }: { dim: string; title: string }) {
  const r = useApi("/sales/breakdown", { dimension: dim });
  return (
    <Panel title={title} note={r.data?.top5_share_pct != null ? `Top 5 customers hold ${r.data.top5_share_pct}% of sales value (concentration).` : undefined}>
      <State loading={r.loading} error={r.error}>
        <Table cols={[{ h: "Name", k: "name" }, { h: "Value KES", num: true, r: (x) => kes(x.value) }, { h: "Bags", num: true, r: (x) => num(x.bags) },
                      { h: "Avg price", num: true, r: (x) => kes(x.avg_price) }, { h: "Share", r: (x) => <Share pct={x.share_pct} /> }]} rows={(r.data?.items || []).slice(0, 15)} />
      </State>
    </Panel>
  );
}

export default function Sales() {
  const [grain, setGrain] = useState("day");
  const [page, setPage] = useState(1);
  const { filters } = useFilters();
  const s = useApi("/sales/summary");
  const t = useApi("/sales/trend", { grain });
  const p = useApi("/sales/prices");
  const lines = useApi("/sales/lines", { page, size: 25 });
  const products: string[] = t.data?.products || [];
  return (
    <div className="page">
      <h1>Sales intelligence</h1>
      <p className="sub">Gross sales, net taxable sales, 16% VAT extracted from inclusive prices, and promotional KES 50 cashback coupon deductions.</p>
      <State loading={s.loading} error={s.error}>
        {s.data && <div className="ledger">
          {[["Gross sales", `KES ${kes(s.data.value)}`, pctTxt(s.data.value_growth_pct)],
            ["Net sales (excl. VAT)", `KES ${kes(s.data.net_value)}`, ""],
            ["VAT (16% extracted)", `KES ${kes(s.data.vat_value)}`, "from VAT-inclusive sales"],
            ["Cashback coupons", `${num(s.data.cashback_coupons || 0)} redeemed`, s.data.cashback_value ? `-KES ${kes(s.data.cashback_value)} promo` : ""],
            ["Backlog debt recorded", `KES ${kes(s.data.previous_debt)}`, "opening customer debt"],
            ["Bags sold", num(s.data.bags), pctTxt(s.data.bags_growth_pct)],
            ["Average price / bag", `KES ${kes(s.data.avg_price)}`, ""],
            ["Active customers", num(s.data.active_customers), ""]].map(([l, v, c]) => (
            <div className="cell" key={l}><div className="lbl">{l}</div><div className="val">{v}</div><div className="chg">{c} {c && String(c).includes("%") ? `vs ${s.data.prev_period}` : ""}</div></div>))}
        </div>}
      </State>
      <Panel title="Sales trend">
        <div className="row" style={{ marginBottom: 8 }}>{["day", "week", "month"].map((g) => <button key={g} className={`btn small ${grain === g ? "" : "alt"}`} onClick={() => setGrain(g)}>{g}</button>)}
          <button className="btn small alt" onClick={() => download("/export/sales.csv", filters, "bulwark_sales.csv")}>Export CSV</button></div>
        <State loading={t.loading} error={t.error}>
          <ResponsiveContainer width="100%" height={260}>
            <BarChart data={t.data?.series || []}>
              <CartesianGrid stroke="#d6dade" vertical={false} /><XAxis dataKey="period" tick={{ fontSize: 11 }} /><YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `${v / 1000}k`} />
              <Tooltip formatter={(v: number) => `KES ${kes(v)}`} /><Legend />
              {products.map((pr) => <Bar key={pr} dataKey={`value_${pr}`} name={pr} stackId="a" fill={(COLORS as any)[pr] || COLORS.neutral} />)}
            </BarChart>
          </ResponsiveContainer>
        </State>
      </Panel>
      <div className="grid g2" style={{ marginTop: 16 }}>
        <Breakdown dim="salesperson" title="Salesperson leaderboard" /><Breakdown dim="region" title="Regions" />
        <Breakdown dim="customer" title="Customers" />
        <Panel title="Product and price analysis" note={p.data?.note}>
          <State loading={p.loading} error={p.error}>
            {Object.entries(p.data?.products || {}).map(([name, v]: any) => (
              <div key={name} style={{ marginBottom: 10 }}>
                <strong>{name}</strong>: most common price KES {kes(v.modal_price)}
                <Table cols={[{ h: "Unit price", num: true, r: (r) => kes(r.price) }, { h: "Bags at this price", num: true, r: (r) => num(r.bags) }]} rows={v.distribution} />
                {v.deviations.length > 0 && <p className="note">{v.deviations.length} line(s) deviate by more than the configured % from the common price (see transactions).</p>}
              </div>
            ))}
          </State>
        </Panel>
      </div>
      <Panel title="Transactions (drill-down)">
        <State loading={lines.loading} error={lines.error}>
          <Table cols={[{ h: "Date", k: "date" }, { h: "Invoice", k: "invoice_no" }, { h: "Customer", k: "customer" }, { h: "Salesperson", k: "salesperson" }, { h: "Region", k: "region" },
                        { h: "Product", k: "product" }, { h: "Bags", num: true, r: (r) => num(r.bags) }, { h: "Price", num: true, r: (r) => kes(r.unit_price) },
                        { h: "Coupons", num: true, r: (r) => (r.cashback_coupons ? `${r.cashback_coupons} (-${kes(r.cashback_amount)})` : "-") },
                        { h: "VAT (16%)", num: true, r: (r) => (r.vat_amount ? kes(r.vat_amount) : "-") },
                        { h: "Net Total", num: true, r: (r) => kes(r.net_amount || r.total) },
                        { h: "Total Payable", num: true, r: (r) => kes(r.total) },
                        { h: "Prev Debt", num: true, r: (r) => (r.previous_debt ? kes(r.previous_debt) : "-") },
                        { h: "Flag", r: (r) => (r.flagged ? <span className="badge b-warning" title={r.stated_total ? `Stated total ${r.stated_total}` : ""}>review</span> : "") }]} rows={lines.data?.items || []} />
          <div className="row" style={{ marginTop: 8 }}>
            <button className="btn small alt" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
            <span>Page {page} of {Math.max(1, Math.ceil((lines.data?.total || 0) / 25))} ({lines.data?.total || 0} lines)</span>
            <button className="btn small alt" disabled={page * 25 >= (lines.data?.total || 0)} onClick={() => setPage(page + 1)}>Next</button>
          </div>
        </State>
      </Panel>
    </div>
  );
}
