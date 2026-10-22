import { useState } from "react";
import { ApiError, api, download, useApi } from "../api";
import { Badge, Empty, ErrorBox, Panel, State, Table, day, num } from "../ui";

const DATASETS = [["sales", "1. Sales"], ["expenses", "2. Expenses & purchases"], ["payments", "3. Customer payments"], ["credit", "4. Credit & repayment behaviour"]];

function Upload() {
  const files = useApi("/uploads", {}, false);
  const batches = useApi("/batches", {}, false);
  const [dataset, setDataset] = useState("sales");
  const [batchId, setBatchId] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [note, setNote] = useState("");

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const input = (e.currentTarget.elements.namedItem("file") as HTMLInputElement);
    if (!input.files?.[0]) return;
    const form = new FormData();
    form.append("file", input.files[0]); form.append("dataset", dataset);
    if (batchId) form.append("batch_id", batchId);
    setBusy(true); setMsg(null);
    try {
      const f = await api("/uploads", { form });
      setMsg({ ok: true, text: `Uploaded as file #${f.id} (${f.status}). Review the preview below, then commit.` });
      input.value = ""; files.reload(); batches.reload(); setOpen(f.id);
    } catch (err) { setMsg({ ok: false, text: (err as ApiError).message }); } finally { setBusy(false); }
  }
  async function commit(id: number, include: boolean) {
    setMsg(null);
    try { await api(`/uploads/${id}/commit`, { body: { include_warnings: include, note: include ? note : undefined } }); setMsg({ ok: true, text: "Committed." }); files.reload(); batches.reload(); }
    catch (err) { setMsg({ ok: false, text: (err as ApiError).message }); }
  }
  return (
    <>
      <div className="grid g2">
        <Panel title="1. Download the templates" note="Always use these templates. Do not rename sheets or headers; keep one row per product per sale.">
          <div className="row">{DATASETS.map(([k, l]) => <button key={k} className="btn alt small" onClick={() => download(`/templates/${k}`, {}, `Bulwark_Template_${l.replace(/[^A-Za-z0-9]+/g, "_")}.xlsx`)}>{l}</button>)}</div>
        </Panel>
        <Panel title="2. Upload a filled template">
          <form onSubmit={submit} className="row">
            <select className="field" style={{ width: 240 }} value={dataset} onChange={(e) => setDataset(e.target.value)} aria-label="Dataset">{DATASETS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
            <select className="field" style={{ width: 200 }} value={batchId} onChange={(e) => setBatchId(e.target.value)} aria-label="Batch">
              <option value="">New batch</option>{(batches.data || []).map((b: any) => <option key={b.id} value={b.id}>Batch #{b.id}{b.complete ? " (complete)" : ""}</option>)}</select>
            <input type="file" name="file" accept=".xlsx" required />
            <button className="btn" disabled={busy}>{busy ? "Uploading…" : "Upload and validate"}</button>
          </form>
          {msg && (msg.ok ? <p className="note up">{msg.text}</p> : <ErrorBox msg={msg.text} />)}
        </Panel>
      </div>
      <Panel title="Batch completeness" note="A reporting period is only complete when every expected dataset has been committed. Partial batches make reports provisional.">
        <State loading={batches.loading} error={batches.error}>
          <Table cols={[{ h: "Batch", r: (b) => `#${b.id} ${b.label}` }, { h: "Committed", r: (b) => b.committed.join(", ") || "none" }, { h: "Missing", r: (b) => b.missing.join(", ") || "none" }, { h: "Status", r: (b) => <Badge v={b.complete ? "ok" : "warning"} /> }]} rows={batches.data || []} empty="No batches yet." />
        </State>
      </Panel>
      <div style={{ height: 16 }} />
      <Panel title="Uploaded files">
        <State loading={files.loading} error={files.error}>
          <Table onRow={(f) => setOpen(f.id)} cols={[{ h: "#", k: "id" }, { h: "Dataset", k: "dataset" }, { h: "File", k: "filename" }, { h: "Status", r: (f) => <Badge v={f.status === "validated" ? "info" : f.status} /> },
            { h: "Rows", num: true, r: (f) => f.counts?.total ?? "" }, { h: "Accepted", num: true, r: (f) => f.counts?.accepted ?? "" }, { h: "Warnings", num: true, r: (f) => f.counts?.warning ?? "" }, { h: "Rejected", num: true, r: (f) => f.counts?.rejected ?? "" },
            { h: "Imported", num: true, r: (f) => f.counts?.imported ?? "" }, { h: "Period", r: (f) => (f.period_start ? `${day(f.period_start)} to ${day(f.period_end)}` : "") }, { h: "Took (s)", num: true, r: (f) => f.duration_s?.toFixed(1) ?? "" }]} rows={files.data || []} empty="No uploads yet." />
        </State>
      </Panel>
      {open !== null && <Preview id={open} onCommit={commit} note={note} setNote={setNote} />}
    </>
  );
}

function Preview({ id, onCommit, note, setNote }: { id: number; onCommit: (id: number, w: boolean) => void; note: string; setNote: (s: string) => void }) {
  const f = useApi(`/uploads/${id}`, {}, false);
  const [status, setStatus] = useState("");
  const p = useApi(`/uploads/${id}/preview`, { status, size: 30 }, false);
  const file = f.data;
  return (
    <div style={{ marginTop: 16 }}>
      <Panel title={`Preview of file #${id}`} note="Rejected rows are never imported but stay visible here with the reason. Warning rows need an explicit approval with a reason.">
        <State loading={f.loading} error={f.error}>
          {file && (
            <>
              {file.error && <ErrorBox msg={file.error} />}
              <div className="row" style={{ margin: "8px 0" }}>
                <span>Issues:</span>{Object.entries(file.issues_by_severity || {}).map(([k, v]) => <span key={k}><Badge v={k} /> {String(v)}</span>)}
                {file.status === "validated" || file.status === "committed" ? (
                  <>
                    <button className="btn small" onClick={() => onCommit(id, false)}>Commit accepted rows</button>
                    <input className="field" style={{ maxWidth: 260 }} placeholder="Reason for approving warnings" value={note} onChange={(e) => setNote(e.target.value)} aria-label="Approval reason" />
                    <button className="btn small alt" disabled={!note.trim()} onClick={() => onCommit(id, true)}>Also import warning rows</button>
                    {file.counts?.pending_warnings > 0 && <span className="note">{file.counts.pending_warnings} warning row(s) not yet imported.</span>}
                  </>
                ) : null}
                {file.status === "failed" && <button className="btn small alt" onClick={() => api(`/uploads/${id}/retry`, { method: "POST" }).then(() => { f.reload(); p.reload(); })}>Retry</button>}
              </div>
              <div className="row" style={{ marginBottom: 8 }}>{[["", "All"], ["accepted", "Accepted"], ["warning", "Warnings"], ["rejected", "Rejected"]].map(([v, l]) => <button key={v} className={`btn small ${status === v ? "" : "alt"}`} onClick={() => setStatus(v)}>{l}</button>)}</div>
              <State loading={p.loading} error={p.error}>
                <Table cols={[{ h: "Sheet", k: "sheet" }, { h: "Row", num: true, k: "row_no" }, { h: "Status", r: (r) => <Badge v={r.status} /> }, { h: "Imported", r: (r) => (r.imported ? "yes" : "") },
                  { h: "Key values", r: (r) => Object.entries(r.data).filter(([, v]) => v).slice(0, 5).map(([k, v]) => `${k}: ${v}`).join(" · ") },
                  { h: "Messages", r: (r) => <ul className="reasons">{r.messages.map((m: any, i: number) => <li key={i}>[{m.severity}] {m.text}</li>)}</ul> }]} rows={p.data?.items || []} />
              </State>
            </>
          )}
        </State>
      </Panel>
    </div>
  );
}

function Exceptions() {
  const [sev, setSev] = useState(""); const [st, setSt] = useState("open");
  const iss = useApi("/issues", { severity: sev, status: st, size: 50 }, false);
  const [sel, setSel] = useState<any>(null); const [note, setNote] = useState(""); const [err, setErr] = useState("");
  const review = useApi("/customers/review", {}, false);
  async function act(status: string) {
    setErr("");
    try { await api(`/issues/${sel.id}`, { method: "PATCH", body: { status, note } }); setSel(null); setNote(""); iss.reload(); } catch (e) { setErr((e as ApiError).message); }
  }
  async function merge(keep: number, drop: number) {
    const reason = window.prompt("Reason for merging these customers (required):");
    if (!reason) return;
    try { await api("/customers/merge", { body: { keep_id: keep, drop_id: drop, note: reason } }); review.reload(); } catch (e) { setErr((e as ApiError).message); }
  }
  return (
    <>
      <Panel title="Exception workbench">
        <div className="row" style={{ marginBottom: 8 }}>
          <select className="field" style={{ width: 160 }} value={sev} onChange={(e) => setSev(e.target.value)} aria-label="Severity"><option value="">All severities</option>{["Critical", "High", "Medium", "Low"].map((s) => <option key={s}>{s}</option>)}</select>
          <select className="field" style={{ width: 160 }} value={st} onChange={(e) => setSt(e.target.value)} aria-label="Status"><option value="">All statuses</option>{["open", "under_review", "resolved", "accepted", "rejected"].map((s) => <option key={s}>{s}</option>)}</select>
          <span className="note">{iss.data?.total ?? 0} issue(s)</span>
        </div>
        <State loading={iss.loading} error={iss.error}>
          <Table onRow={setSel} cols={[{ h: "Severity", r: (i) => <Badge v={i.severity} /> }, { h: "Category", k: "category" }, { h: "File", k: "file_id" }, { h: "Where", r: (i) => (i.sheet ? `${i.sheet} row ${i.row_no ?? ""}` : "file") }, { h: "Explanation", k: "explanation" }, { h: "Status", k: "status" }]} rows={iss.data?.items || []} empty="No issues match." />
        </State>
      </Panel>
      {sel && (
        <aside className="drawer" aria-label="Issue detail">
          <div className="row" style={{ justifyContent: "space-between" }}><h1>Issue #{sel.id}</h1><button className="btn alt small" onClick={() => setSel(null)}>Close</button></div>
          <p><Badge v={sel.severity} /> {sel.category}</p>
          <p>{sel.explanation}</p>
          <p><strong>Observed:</strong> {sel.observed ?? "n/a"}<br /><strong>Expected:</strong> {sel.expected ?? "n/a"}</p>
          <p><strong>Business impact:</strong> {sel.impact}</p><p><strong>Recommended resolution:</strong> {sel.recommendation}</p>
          {sel.resolution_note && <p><strong>Resolution note:</strong> {sel.resolution_note}</p>}
          <textarea className="field" rows={3} placeholder="Reason / comment (required to resolve, accept or reject)" value={note} onChange={(e) => setNote(e.target.value)} />
          {err && <ErrorBox msg={err} />}
          <div className="row" style={{ marginTop: 8 }}>{[["under_review", "Mark under review"], ["resolved", "Resolved"], ["accepted", "Accept with reason"], ["rejected", "Reject"]].map(([s, l]) => <button key={s} className="btn small alt" onClick={() => act(s)}>{l}</button>)}</div>
        </aside>
      )}
      <div style={{ height: 16 }} />
      <Panel title="Customer matches awaiting confirmation" note="Similar names are never merged automatically. Confirm only when you are sure they are the same customer.">
        <State loading={review.loading} error={review.error}>
          {(review.data || []).length === 0 ? <Empty>No customers need review.</Empty> : (review.data || []).map((c: any) => (
            <div key={c.id} style={{ marginBottom: 8 }}><strong>{c.name}</strong> may match: {c.candidates.length ? c.candidates.map((k: any) => <span key={k.id} className="row" style={{ display: "inline-flex", marginLeft: 8 }}>{k.name} ({k.similarity}) <button className="btn small alt" onClick={() => merge(k.id, c.id)}>Merge into this one</button></span>) : "no close candidates"}
              <button className="btn small alt" style={{ marginLeft: 8 }} onClick={() => api(`/customers/${c.id}/dismiss-review`, { method: "POST" }).then(review.reload)}>Not a duplicate</button></div>))}
        </State>
      </Panel>
    </>
  );
}

function Monitoring() {
  const m = useApi("/monitoring", {}, false);
  const d = m.data;
  return (
    <State loading={m.loading} error={m.error}>
      {d && (
        <div className="grid g2">
          <Panel title="Open issues"><div className="row">{Object.entries(d.open_by_severity).map(([k, v]) => <span key={k}><Badge v={k} /> {String(v)}</span>)}</div>
            <p className="note">Age of unresolved issues: {Object.entries(d.open_age).map(([k, v]) => `${k}: ${v}`).join(" · ") || "none"}</p></Panel>
          <Panel title="Processing health"><p>Failed jobs: <strong>{d.failed_jobs}</strong> · Average processing time: <strong>{d.avg_processing_s ?? "n/a"} s</strong></p>
            <p>Reconciliation issues recorded: <strong>{d.reconciliation_issues_total}</strong> · Duplicate flags: <strong>{d.duplicate_flags_total}</strong></p></Panel>
          <Panel title="Open issues by category" flat><Table cols={[{ h: "Category", k: "k" }, { h: "Open", num: true, k: "n" }]} rows={Object.entries(d.open_by_category).map(([k, n]) => ({ k, n }))} empty="None." /></Panel>
          <Panel title="Recent files" flat><Table cols={[{ h: "#", k: "id" }, { h: "Dataset", k: "dataset" }, { h: "Status", r: (f) => <Badge v={f.status === "validated" ? "info" : f.status} /> }, { h: "Rows", num: true, r: (f) => num(f.counts?.total ?? 0) }, { h: "Secs", num: true, r: (f) => f.duration_s?.toFixed(1) ?? "" }]} rows={d.files.slice(0, 8)} /></Panel>
        </div>
      )}
    </State>
  );
}

export default function Data() {
  const [tab, setTab] = useState("upload");
  return (
    <div className="page">
      <h1>Data quality and uploads</h1>
      <p className="sub">Every upload is validated into a staging area first. Nothing reaches the dashboards until accepted rows are committed.</p>
      <div className="tabs" role="tablist">{[["upload", "Upload and preview"], ["issues", "Exceptions"], ["monitor", "Monitoring"]].map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>)}</div>
      {tab === "upload" && <Upload />}{tab === "issues" && <Exceptions />}{tab === "monitor" && <Monitoring />}
    </div>
  );
}
