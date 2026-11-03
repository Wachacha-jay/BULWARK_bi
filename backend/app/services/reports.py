"""Weekly management report: JSON payload + Excel + PDF. Marked provisional (or blocked) when data is incomplete."""
import os

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import func

from ..config import get_settings
from ..models import Issue, Recommendation, ReportRun, UploadBatch
from .credit import credit_risk
from .metrics import collections, customers_view, executive, expenses_summary, receivables, regional, sales_breakdown, sales_summary, period_label
from ..ingest.pipeline import batch_status


class ReportBlocked(Exception):
    def __init__(self, reasons):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def readiness(db, f) -> list[str]:
    reasons = []
    batch = db.query(UploadBatch).order_by(UploadBatch.id.desc()).first()
    if batch:
        st = batch_status(db, batch, f.cfg)
        if not st["complete"]:
            reasons.append(f"Latest upload batch #{batch.id} is incomplete; missing: {', '.join(st['missing'])}.")
    else:
        reasons.append("No uploads exist.")
    crit = db.query(func.count(Issue.id)).filter(Issue.status.in_(("open", "under_review")), Issue.severity == "Critical").scalar()
    if crit:
        reasons.append(f"{crit} critical data-quality issue(s) are unresolved.")
    rec = db.query(func.count(Issue.id)).filter(Issue.status.in_(("open", "under_review")), Issue.severity == "High", Issue.category.like("%mismatch%")).scalar()
    if rec:
        reasons.append(f"{rec} unresolved reconciliation difference(s).")
    return reasons


def build_payload(db, f) -> dict:
    ex, s, c, r, e, rg = executive(db, f), sales_summary(db, f), collections(db, f), receivables(db, f), expenses_summary(db, f), regional(db, f)
    risk = credit_risk(db, f)
    tiers = {"High": 0, "Elevated": 1, "Watch": 2}
    follow = sorted((v for v in risk.values() if v["tier"] in ("High", "Elevated")), key=lambda v: (tiers[v["tier"]], -v["overdue"]))[:10]
    recs = db.query(Recommendation).filter(Recommendation.status.in_(("new", "acknowledged", "in_progress"))).all()
    order = {"High": 0, "Medium": 1, "Low": 2}
    recs = sorted(recs, key=lambda x: (order.get(x.priority, 3), -(float(x.impact_kes or 0))))[:10]
    sev = {k: n for k, n in db.query(Issue.severity, func.count()).filter(Issue.status.in_(("open", "under_review"))).group_by(Issue.severity)}
    summary = [f"Sales KES {s['value']:,.0f} ({_p(s['value_growth_pct'])} vs {s['prev_period']}); {s['bags']:,.0f} bags.",
               f"Payments received KES {c['total']:,.0f} ({_p(c['growth_pct'])} vs previous period).",
               (f"Outstanding KES {r['total']:,.0f} as at {r['snapshot_date']}; overdue KES {r['overdue']:,.0f} ({r['overdue_share_pct']}%)." if r.get("snapshot_date")
                else "No aging snapshot loaded."),
               f"Operating expenses KES {e['expenses']:,.0f} (partial cost view); raw-material purchases KES {e['purchases']:,.0f} tracked separately."]
    return {"period": period_label(f), "summary": summary, "kpis": ex["kpis"], "sales": {"summary": s, "by_salesperson": sales_breakdown(db, f, "salesperson")["items"],
            "by_region": sales_breakdown(db, f, "region")["items"], "top_customers": sales_breakdown(db, f, "customer")["items"][:10]},
            "collections": c, "receivables": {k: r.get(k) for k in ("snapshot_date", "total", "overdue", "overdue_share_pct", "distribution", "movement", "note")},
            "follow_up": follow, "expenses": e, "regional": rg,
            "data_quality": {"open_by_severity": sev}, "actions": [{"priority": x.priority, "title": x.title, "action": x.action, "what": x.what_happened} for x in recs],
            "limitations": ["Sales values are gross as recorded; revenue recognition and VAT treatment are unconfirmed.",
                            "Cost views are partial: no cost of goods sold or inventory data, so no margin or profit is shown.",
                            "Recommendations are rule-based indications, not forecasts.", *( [rg["note"]] if rg.get("note") else [])]}


def _p(v):
    return "n/a" if v is None else f"{v:+.1f}%"


def generate_report(db, f, user_id) -> ReportRun:
    reasons = readiness(db, f)
    if reasons and f.cfg["report_policy"] == "block":
        raise ReportBlocked(reasons)
    payload = build_payload(db, f)
    payload["status_reasons"] = reasons
    run = ReportRun(as_of=f.as_of, period_start=f.date_from, period_end=f.date_to, status="provisional" if reasons else "official", reasons=reasons,
                    payload=payload, created_by=user_id)
    db.add(run)
    db.flush()
    d = get_settings().report_dir
    os.makedirs(d, exist_ok=True)
    run.xlsx_path, run.pdf_path = os.path.join(d, f"report_{run.id}.xlsx"), os.path.join(d, f"report_{run.id}.pdf")
    _xlsx(run, payload)
    _pdf(run, payload, db)
    db.commit()
    return run


def _xlsx(run, p):
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append([f"Bulwark weekly report ({run.status.upper()})", p["period"]])
    ws["A1"].font = Font(bold=True, size=13)
    for line in p["summary"]:
        ws.append([line])
    for line in run.reasons:
        ws.append(["PROVISIONAL: " + line])
    for kp in p["kpis"]:
        ws.append([kp["label"], kp["value"], kp["unit"], kp["definition"]])
    def sheet(name, headers, rows):
        w = wb.create_sheet(name)
        w.append(headers)
        for c in w[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3864")
        for r in rows:
            w.append(r)
        for col in w.columns:
            w.column_dimensions[col[0].column_letter].width = 22
    sheet("By salesperson", ["Salesperson", "Value KES", "Bags", "Share %"], [[i["name"], i["value"], i["bags"], i["share_pct"]] for i in p["sales"]["by_salesperson"]])
    sheet("By region", ["Region", "Value KES", "Bags", "Share %"], [[i["name"], i["value"], i["bags"], i["share_pct"]] for i in p["sales"]["by_region"]])
    sheet("Follow-up", ["Customer", "Tier", "Total", "Overdue", "Reasons"], [[v["customer"], v["tier"], v["total"], v["overdue"], "; ".join(x["text"] for x in v["reasons"])] for v in p["follow_up"]])
    sheet("Actions", ["Priority", "Title", "What happened", "Action"], [[a["priority"], a["title"], a["what"], a["action"]] for a in p["actions"]])
    sheet("Limitations", ["Note"], [[x] for x in p["limitations"]])
    wb.save(run.xlsx_path)


def _pdf(run, p, db):
    st = getSampleStyleSheet()
    from base64 import b64decode
    from io import BytesIO
    from ..models import Setting
    from xml.sax.saxutils import escape
    keys = ("business_name", "business_tagline", "business_address", "business_phone", "business_email", "business_website", "business_registration", "business_logo_data")
    profile = {x.key: x.value for x in db.query(Setting).filter(Setting.key.in_(keys)).all()}
    name = escape(str(profile.get("business_name") or "Bulwark Industries"))
    doc = SimpleDocTemplate(run.pdf_path, pagesize=A4, title=f"{name} management report")
    el = []
    logo = profile.get("business_logo_data")
    if logo:
        try:
            el.append(Image(BytesIO(b64decode(logo)), width=120, height=48, kind="proportional"))
        except Exception:
            pass
    el.extend([Paragraph(name, st["Title"])])
    for k in ("business_tagline", "business_address", "business_phone", "business_email", "business_website", "business_registration"):
        if profile.get(k):
            el.append(Paragraph(escape(str(profile[k])), st["Normal"]))
    el.extend([Spacer(1, 8), Paragraph(f"Weekly management report {'(PROVISIONAL)' if run.status == 'provisional' else ''}", st["Heading1"]), Paragraph(p["period"], st["Normal"]), Spacer(1, 8)])
    for line in run.reasons:
        el.append(Paragraph(f"<font color='#B00020'><b>Provisional:</b> {line}</font>", st["Normal"]))
    el.append(Paragraph("Executive summary", st["Heading2"]))
    for line in p["summary"]:
        el.append(Paragraph("• " + line, st["Normal"]))
    def table(title, headers, rows):
        el.append(Paragraph(title, st["Heading2"]))
        t = Table([headers] + rows, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3864")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("FONTSIZE", (0, 0), (-1, -1), 8), ("GRID", (0, 0), (-1, -1), 0.25, colors.grey)]))
        el.append(t)
    table("Sales by salesperson", ["Salesperson", "Value KES", "Bags", "Share %"], [[i["name"], f"{i['value']:,.0f}", f"{i['bags']:,.0f}", i["share_pct"]] for i in p["sales"]["by_salesperson"]])
    table("Sales by region", ["Region", "Value KES", "Bags", "Share %"], [[i["name"], f"{i['value']:,.0f}", f"{i['bags']:,.0f}", i["share_pct"]] for i in p["sales"]["by_region"]])
    if p["follow_up"]:
        table("Customers needing follow-up", ["Customer", "Tier", "Overdue KES", "Why"], [[v["customer"][:28], v["tier"], f"{v['overdue']:,.0f}", "; ".join(x["text"] for x in v["reasons"])[:70]] for v in p["follow_up"]])
    if p["actions"]:
        table("Recommended actions", ["Priority", "Action"], [[a["priority"], Paragraph(a["title"] + " - " + a["action"], st["BodyText"])] for a in p["actions"]])
    el.append(Paragraph("Limitations", st["Heading2"]))
    for x in p["limitations"]:
        el.append(Paragraph("• " + x, st["Normal"]))
    doc.build(el)
