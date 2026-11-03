import { useState } from "react";
import { ApiError, api, useApi } from "../api";
import { ErrorBox, Panel, State, Table, day } from "../ui";

export default function Admin() {
  const business = useApi("/business-settings", {}, false);
  const settings = useApi("/settings", {}, false);
  const users = useApi("/users", {}, false);
  const audit = useApi("/audit", { size: 40 }, false);
  const [err, setErr] = useState("");
  const [nu, setNu] = useState({ email: "", full_name: "", password: "", role: "Read-only Analyst", salesperson_scope: "" });
  const [profile, setProfile] = useState<any>({}); const [businessSaved, setBusinessSaved] = useState(false);
  if (business.data && !Object.keys(profile).length) setProfile(business.data);
  async function save(key: string, raw: string, orig: any) {
    setErr("");
    let value: any = raw;
    try { value = typeof orig === "string" ? raw : JSON.parse(raw); } catch { setErr(`${key}: value is not valid JSON`); return; }
    try { await api(`/settings/${key}`, { method: "PUT", body: { value } }); settings.reload(); } catch (e) { setErr((e as ApiError).message); }
  }
  async function addUser(e: React.FormEvent) {
    e.preventDefault(); setErr("");
    try { await api("/users", { body: { ...nu, salesperson_scope: nu.salesperson_scope || null } }); setNu({ ...nu, email: "", password: "", full_name: "" }); users.reload(); } catch (x) { setErr((x as ApiError).message); }
  }
  async function saveBusiness(e: React.FormEvent) { e.preventDefault(); setErr(""); setBusinessSaved(false); try { const fields = ["business_name", "business_tagline", "business_address", "business_phone", "business_email", "business_website", "business_registration"]; const body = Object.fromEntries(fields.map((key) => [key, profile[key] || ""])); const next = await api("/business-settings", { method: "PUT", body }); setProfile(next); setBusinessSaved(true); } catch (e) { setErr((e as ApiError).message); } }
  async function uploadLogo(file?: File) { if (!file) return; setErr(""); const form = new FormData(); form.append("file", file); try { await api("/business-settings/logo", { form }); const next = await api("/business-settings"); setProfile(next); setBusinessSaved(true); } catch (e) { setErr((e as ApiError).message); } }
  return (
    <div className="page">
      <h1>Administration</h1>
      {err && <ErrorBox msg={err} />}
      <Panel title="Business identity" note="These details and your logo appear in newly generated PDF reports. The logo is stored with your database settings.">
        <State loading={business.loading} error={business.error}>
          <form onSubmit={saveBusiness} className="business-settings">
            <div className="business-logo-card"><div className="business-logo-preview">{profile.business_logo_data ? <img alt="Business logo preview" src={`data:${profile.business_logo_type};base64,${profile.business_logo_data}`} /> : <span>LOGO</span>}</div><div><strong>Company logo</strong><p className="note">PNG or JPEG · up to 2 MB</p><label className="btn alt small">Upload logo<input type="file" accept="image/png,image/jpeg" hidden onChange={(e) => uploadLogo(e.target.files?.[0])} /></label></div></div>
            <div className="business-fields">{[["business_name","Business name"],["business_tagline","Tagline"],["business_address","Postal or street address"],["business_phone","Phone"],["business_email","Email"],["business_website","Website"],["business_registration","Registration / tax number"]].map(([key,label]) => <label className="business-field" key={key}>{label}<input className="field" value={profile[key] || ""} onChange={(e) => setProfile({ ...profile, [key]: e.target.value })} maxLength={500} /></label>)}</div>
            <div className="row" style={{ justifyContent: "flex-end", marginTop: 16 }}>{businessSaved && <span className="note" role="status">Saved for future reports</span>}<button className="btn">Save business profile</button></div>
          </form>
        </State>
      </Panel>
      <div style={{ height: 16 }} />
      <div className="grid g2">
        <Panel title="Business rules and thresholds" note="Changes are audited. Values are JSON (numbers, lists, objects) except plain text settings.">
          <State loading={settings.loading} error={settings.error}>
            <div className="scroll"><table className="tbl"><thead><tr><th>Setting</th><th>Value</th></tr></thead><tbody>
              {(settings.data || []).map((s: any) => (
                <tr key={s.key}><td><strong>{s.key}</strong><div className="note">{s.description}</div></td>
                  <td><input className="field" defaultValue={typeof s.value === "string" ? s.value : JSON.stringify(s.value)} onBlur={(e) => { const v = e.target.value; if (v !== (typeof s.value === "string" ? s.value : JSON.stringify(s.value))) save(s.key, v, s.value); }} aria-label={s.key} /></td></tr>))}
            </tbody></table></div>
          </State>
        </Panel>
        <div>
          <Panel title="Users">
            <State loading={users.loading} error={users.error}><Table cols={[{ h: "Email", k: "email" }, { h: "Role", k: "role" }, { h: "Scoped to", r: (u) => u.salesperson_scope || "all" }, { h: "Active", r: (u) => (u.is_active ? "yes" : "no") }]} rows={users.data || []} /></State>
            <form onSubmit={addUser} className="row" style={{ marginTop: 10 }}>
              <input className="field" style={{ width: 190 }} placeholder="Email" value={nu.email} onChange={(e) => setNu({ ...nu, email: e.target.value })} required />
              <input className="field" style={{ width: 150 }} type="password" placeholder="Password (10+ chars)" value={nu.password} onChange={(e) => setNu({ ...nu, password: e.target.value })} required minLength={10} />
              <select className="field" style={{ width: 170 }} value={nu.role} onChange={(e) => setNu({ ...nu, role: e.target.value })}>{["Administrator", "Management", "Finance", "Sales Manager", "Read-only Analyst"].map((r) => <option key={r}>{r}</option>)}</select>
              <input className="field" style={{ width: 150 }} placeholder="Restrict to salesperson" value={nu.salesperson_scope} onChange={(e) => setNu({ ...nu, salesperson_scope: e.target.value })} />
              <button className="btn small">Add user</button>
            </form>
          </Panel>
          <div style={{ height: 16 }} />
          <Panel title="Audit trail (latest)" flat>
            <State loading={audit.loading} error={audit.error}><Table cols={[{ h: "When", r: (a) => day(a.at) }, { h: "User", k: "user_id" }, { h: "Action", k: "action" }, { h: "Entity", r: (a) => `${a.entity ?? ""} ${a.entity_id ?? ""}` }]} rows={audit.data?.items || []} /></State>
          </Panel>
        </div>
      </div>
    </div>
  );
}
