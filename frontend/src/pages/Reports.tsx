import { useState } from "react";
import { ApiError, api, download, useApi, useFilters } from "../api";
import { Badge, ErrorBox, Panel, State, Table, day } from "../ui";

export default function Reports() {
  const { filters } = useFilters();
  const list = useApi("/reports", {}, false);
  const [err, setErr] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  async function gen() {
    setBusy(true); setErr(null);
    try { await api("/reports/generate", { method: "POST", params: filters }); list.reload(); } catch (e) { setErr(e as ApiError); } finally { setBusy(false); }
  }
  return (
    <div className="page">
      <h1>Weekly management reports</h1>
      <p className="sub">A report is generated automatically when a batch becomes complete. If the batch is incomplete or critical issues are open, the report is marked PROVISIONAL (or blocked, if the policy setting says so).</p>
      <div className="row" style={{ marginBottom: 12 }}><button className="btn" disabled={busy} onClick={gen}>Generate report for the selected period</button></div>
      {err && <ErrorBox msg={`${err.message}${err.reasons ? ": " + err.reasons.join(" ") : ""}`} />}
      <Panel>
        <State loading={list.loading} error={list.error}>
          <Table cols={[{ h: "#", k: "id" }, { h: "As at", r: (r) => day(r.as_of) }, { h: "Period", r: (r) => `${day(r.period_start)} to ${day(r.period_end)}` }, { h: "Status", r: (r) => <Badge v={r.status} /> },
            { h: "Reasons", r: (r) => (r.reasons || []).join(" ") }, { h: "Download", r: (r) => <span className="row"><button className="btn small alt" onClick={() => download(`/reports/${r.id}/download`, { format: "pdf" }, `bulwark_report_${r.id}.pdf`)}>PDF</button><button className="btn small alt" onClick={() => download(`/reports/${r.id}/download`, { format: "xlsx" }, `bulwark_report_${r.id}.xlsx`)}>Excel</button></span> }]} rows={list.data || []} empty="No reports generated yet." />
        </State>
      </Panel>
    </div>
  );
}
