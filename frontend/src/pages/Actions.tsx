import { useState } from "react";
import { ApiError, api } from "../api";
import { useApi } from "../api";
import { Badge, ErrorBox, Panel, State, kes } from "../ui";

export default function Actions() {
  const [status, setStatus] = useState("");
  const r = useApi("/recommendations", { status }, false);
  const [open, setOpen] = useState<number | null>(null);
  const [note, setNote] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  async function patch(id: number, body: any) {
    setErr("");
    try { await api(`/recommendations/${id}`, { method: "PATCH", body }); setNote(""); r.reload(); } catch (e) { setErr((e as ApiError).message); }
  }
  async function generate() {
    setBusy(true); setErr("");
    try { await api("/recommendations/generate", { method: "POST" }); r.reload(); } catch (e) { setErr((e as ApiError).message); } finally { setBusy(false); }
  }
  return (
    <div className="page">
      <h1>Recommended actions</h1>
      <p className="sub">Rule-based and explainable: each item shows the evidence, the metric and the threshold that triggered it. These are prompts for management follow-up, not forecasts.</p>
      <div className="row" style={{ marginBottom: 12 }}>
        {[["", "All"], ["new", "New"], ["acknowledged", "Acknowledged"], ["in_progress", "In progress"], ["done", "Done"], ["dismissed", "Dismissed"]].map(([v, l]) => <button key={v} className={`btn small ${status === v ? "" : "alt"}`} onClick={() => setStatus(v)}>{l}</button>)}
        <button className="btn small" disabled={busy} onClick={generate}>Re-run rules</button>
      </div>
      {err && <ErrorBox msg={err} />}
      <State loading={r.loading} error={r.error}>
        {(r.data?.items || []).length === 0 && <div className="empty">No recommendations yet. Commit data and re-run the rules.</div>}
        {(r.data?.items || []).map((x: any) => (
          <Panel key={x.id} flat>
            <div className="row" style={{ justifyContent: "space-between" }}>
              <div><Badge v={x.priority} /> <strong>{x.title}</strong> <span className="note">· {x.status.replace("_", " ")}{x.impact_kes ? ` · potential impact KES ${kes(x.impact_kes)}` : ""}</span></div>
              <button className="btn small alt" onClick={() => setOpen(open === x.id ? null : x.id)}>{open === x.id ? "Hide" : "Details"}</button>
            </div>
            <p style={{ margin: "6px 0" }}>{x.what_happened}</p>
            <p style={{ margin: "6px 0" }}><strong>Recommended action:</strong> {x.action}</p>
            {open === x.id && (
              <>
                <p className="note"><strong>Why it matters:</strong> {x.why_it_matters}<br /><strong>Triggered by:</strong> {x.metric}; threshold {x.threshold}.<br /><strong>Confidence / limitations:</strong> {x.confidence_note}</p>
                <pre className="note" style={{ whiteSpace: "pre-wrap" }}>{JSON.stringify(x.evidence, null, 1)}</pre>
                <div className="row">
                  <input className="field" style={{ maxWidth: 320 }} placeholder="Follow-up note or outcome" value={note} onChange={(e) => setNote(e.target.value)} aria-label="Note" />
                  {["acknowledged", "in_progress", "done", "dismissed"].map((s) => <button key={s} className="btn small alt" onClick={() => patch(x.id, { status: s, note })}>{s.replace("_", " ")}</button>)}
                  <button className="btn small alt" disabled={!note.trim()} onClick={() => patch(x.id, { outcome: note })}>Record outcome</button>
                </div>
              </>
            )}
          </Panel>
        ))}
      </State>
    </div>
  );
}
