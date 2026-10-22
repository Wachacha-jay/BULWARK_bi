import { ReactNode } from "react";

export const kes = (n: number | null | undefined, d = 0) => (n === null || n === undefined ? "n/a" : new Intl.NumberFormat("en-KE", { maximumFractionDigits: d, minimumFractionDigits: d }).format(n));
export const num = (n: number | null | undefined, d = 0) => kes(n, d);
export const pctTxt = (n: number | null | undefined) => (n === null || n === undefined ? "n/a" : `${n > 0 ? "+" : ""}${n.toFixed(1)}%`);
export const day = (s?: string | null) => (s ? new Date(s).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" }) : "n/a");
export const COLORS = { Economy: "#2f5d7c", Premium: "#b8860b", neutral: "#6b7a89", risk: "#b3261e", ok: "#2e7d5b" };

export function Loading() { return <div className="loading" role="status">Loading…</div>; }
export function ErrorBox({ msg }: { msg: string }) { return <div className="error" role="alert">{msg}</div>; }
export function Empty({ children }: { children: ReactNode }) { return <div className="empty">{children}</div>; }
export function Badge({ v }: { v: string }) { return <span className={`badge b-${v}`}>{v}</span>; }

export function Panel({ title, children, note, flat }: { title?: string; children: ReactNode; note?: string; flat?: boolean }) {
  return (
    <section className={`panel ${flat ? "flat" : ""}`}>
      {title && <h2>{title}</h2>}
      {children}
      {note && <p className="note">{note}</p>}
    </section>
  );
}

export function State({ loading, error, children }: { loading: boolean; error: string | null; children: ReactNode }) {
  if (error) return <ErrorBox msg={error} />;
  if (loading) return <Loading />;
  return <>{children}</>;
}

export function Ledger({ kpis }: { kpis: any[] }) {
  return (
    <div className="ledger" role="list">
      {kpis.map((k) => (
        <div className="cell" role="listitem" key={k.key}>
          <div className="lbl">{k.label}</div>
          <div className="val">{k.unit === "KES" ? "KES " : ""}{num(k.value)}{k.unit === "bags" && <small>bags</small>}{k.unit === "%" && <small>%</small>}</div>
          {k.comparison && <div className={`chg ${(k.comparison.change_pct ?? 0) >= 0 ? "up" : "down"}`}>{pctTxt(k.comparison.change_pct)} <span style={{ color: "var(--ink-2)" }}>{k.comparison.label}</span></div>}
          <div className="def">{k.definition}</div>
          <div className="def" style={{ borderTop: 0, paddingTop: 0 }}>Period: {k.period}</div>
          {k.caveat && <div className="def" style={{ borderTop: 0, paddingTop: 0, color: "var(--warn)" }}>{k.caveat}</div>}
        </div>
      ))}
    </div>
  );
}

export function Table({ cols, rows, onRow, empty = "No rows for the selected filters." }: {
  cols: { h: string; k?: string; r?: (row: any) => ReactNode; num?: boolean }[]; rows: any[]; onRow?: (row: any) => void; empty?: string;
}) {
  if (!rows.length) return <Empty>{empty}</Empty>;
  return (
    <div className="scroll">
      <table className="tbl">
        <thead><tr>{cols.map((c) => <th key={c.h} className={c.num ? "num" : ""}>{c.h}</th>)}</tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className={onRow ? "click" : ""} onClick={onRow ? () => onRow(r) : undefined} tabIndex={onRow ? 0 : undefined}
                onKeyDown={onRow ? (e) => e.key === "Enter" && onRow(r) : undefined}>
              {cols.map((c) => <td key={c.h} className={c.num ? "num" : ""}>{c.r ? c.r(r) : c.k ? r[c.k] : null}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Share({ pct }: { pct: number }) {
  return <div className="bar" aria-label={`${pct}%`}><i style={{ width: `${Math.min(100, pct)}%` }} /></div>;
}
