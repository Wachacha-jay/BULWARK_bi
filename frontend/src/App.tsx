import { useEffect, useState } from "react";
import { NavLink, Route, Routes, Navigate } from "react-router-dom";
import { ApiError, Filters, FilterCtx, api, emptyFilters, getToken, setToken, useApi } from "./api";
import Actions from "./pages/Actions";
import Admin from "./pages/Admin";
import Credit from "./pages/Credit";
import Customers from "./pages/Customers";
import Data from "./pages/Data";
import Executive from "./pages/Executive";
import Expenses from "./pages/Expenses";
import Regions from "./pages/Regions";
import Reports from "./pages/Reports";
import Sales from "./pages/Sales";
import { day } from "./ui";

function Login({ onDone }: { onDone: () => void }) {
  const [email, setEmail] = useState(""); const [password, setPassword] = useState(""); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setErr("");
    try { const r = await api("/auth/login", { body: { email, password } }); setToken(r.access_token); onDone(); } catch (x) { setErr((x as ApiError).message); } finally { setBusy(false); }
  }
  return (
    <form className="login" onSubmit={submit}>
      <h1>Bulwark BI</h1><p className="sub">Sign in to the management decision-support platform.</p>
      <label>Email<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus /></label>
      <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
      {err && <div className="error" role="alert" style={{ marginBottom: 10 }}>{err}</div>}
      <button className="btn" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
    </form>
  );
}

function FilterBar({ filters, setFilters }: { filters: Filters; setFilters: (f: Filters) => void }) {
  const meta = useApi("/meta", {}, false);
  const m = meta.data;
  const set = (k: keyof Filters) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setFilters({ ...filters, [k]: e.target.value });
  return (
    <div className="filters" role="search" aria-label="Filters">
      <label>From<input type="date" value={filters.date_from} onChange={set("date_from")} min={m?.data_from} max={m?.data_to} /></label>
      <label>To<input type="date" value={filters.date_to} onChange={set("date_to")} min={m?.data_from} max={m?.data_to} /></label>
      <label>Region<select value={filters.region} onChange={set("region")}><option value="">All</option>{(m?.regions || []).map((r: string) => <option key={r}>{r}</option>)}</select></label>
      <label>Salesperson<select value={filters.salesperson} onChange={set("salesperson")} disabled={!!m?.user.scoped_to}><option value="">All</option>{(m?.salespeople || []).map((r: string) => <option key={r}>{r}</option>)}</select></label>
      <label>Product<select value={filters.product} onChange={set("product")}><option value="">All</option>{(m?.products || []).map((r: string) => <option key={r}>{r}</option>)}</select></label>
      <button className="btn alt small" onClick={() => setFilters(emptyFilters)}>Reset</button>
      <span className="note" style={{ marginLeft: "auto" }}>{m?.data_from ? `Data ${day(m.data_from)} to ${day(m.data_to)}` : "No sales data yet"}{!filters.date_from && m?.data_from ? " · default: latest 30 days" : ""}</span>
    </div>
  );
}

export default function App() {
  const [authed, setAuthed] = useState(!!getToken());
  const [filters, setFilters] = useState<Filters>(emptyFilters);
  const [me, setMe] = useState<any>(null);
  useEffect(() => { if (authed) api("/auth/me").then(setMe).catch(() => setAuthed(false)); }, [authed]);
  if (!authed) return <Login onDone={() => setAuthed(true)} />;
  const role = me?.role; const scoped = !!me?.salesperson_scope;
  const links: [string, string, boolean][] = [["/", "Executive", true], ["/sales", "Sales", true], ["/credit", "Credit & collections", true], ["/expenses", "Expenses", true], ["/customers", "Customers", true], ["/regions", "Regions", true],
    ["/actions", "Recommended actions", !scoped], ["/reports", "Weekly reports", !scoped], ["/data", "Data quality & uploads", !scoped], ["/admin", "Administration", role === "Administrator"]];
  return (
    <FilterCtx.Provider value={{ filters, setFilters }}>
      <div className="app">
        <aside className="rail">
          <div className="brand">Bulwark BI<small>Decision support</small></div>
          <nav aria-label="Main">{links.filter((l) => l[2]).map(([to, label]) => <NavLink key={to} to={to} end={to === "/"}>{label}</NavLink>)}</nav>
          <div className="who">{me?.email}<br />{role}{scoped ? ` · ${me.salesperson_scope} only` : ""}<br /><button className="btn alt small" style={{ color: "#fff", borderColor: "#fff" }} onClick={() => { setToken(null); setAuthed(false); }}>Sign out</button></div>
        </aside>
        <div className="main">
          <FilterBar filters={filters} setFilters={setFilters} />
          <Routes>
            <Route path="/" element={<Executive />} /><Route path="/sales" element={<Sales />} /><Route path="/credit" element={<Credit />} />
            <Route path="/expenses" element={<Expenses />} /><Route path="/customers" element={<Customers />} /><Route path="/regions" element={<Regions />} />
            <Route path="/actions" element={<Actions />} /><Route path="/reports" element={<Reports />} /><Route path="/data" element={<Data />} />
            <Route path="/admin" element={<Admin />} /><Route path="*" element={<Navigate to="/" />} />
          </Routes>
        </div>
      </div>
    </FilterCtx.Provider>
  );
}
