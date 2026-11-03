"""Recommendations (action tracking), weekly reports, settings, audit and health."""
import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi import UploadFile, File
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import get_filters, unscoped
from ..models import AuditEvent, Recommendation, RecommendationEvent, ReportRun, Setting, User
from ..security import ANALYSTS, current_user, require
from ..services import recommendations as recs
from ..services import reports
from ..services.metrics import Filters, resolve
from ..services.settings import DEFAULTS, load_cfg

log = logging.getLogger("work")
router = APIRouter(prefix="/api", tags=["work"])
REC_STATUS = ("new", "acknowledged", "in_progress", "done", "dismissed")
BUSINESS_KEYS = ("business_name", "business_tagline", "business_address", "business_phone", "business_email", "business_website", "business_registration", "business_logo_data", "business_logo_type")
BUSINESS_DEFAULTS = {"business_name": "Bulwark Industries", "business_tagline": "Management decision support", "business_address": "", "business_phone": "", "business_email": "", "business_website": "", "business_registration": "", "business_logo_data": "", "business_logo_type": ""}


def _business_profile(db):
    rows = {x.key: x.value for x in db.query(Setting).filter(Setting.key.in_(BUSINESS_KEYS)).all()}
    return {key: rows.get(key, default) for key, default in BUSINESS_DEFAULTS.items()}


@router.get("/business-settings")
def get_business_settings(db: Session = Depends(get_db), _: User = Depends(require("Administrator"))):
    return _business_profile(db)


@router.put("/business-settings")
def put_business_settings(body: dict, db: Session = Depends(get_db), user: User = Depends(require("Administrator"))):
    allowed = set(BUSINESS_KEYS) - {"business_logo_data", "business_logo_type"}
    for key, value in body.items():
        if key not in allowed or not isinstance(value, str):
            raise HTTPException(422, f"Invalid business setting: {key}")
        if len(value) > 500:
            raise HTTPException(422, f"{key} must be 500 characters or fewer")
    for key, value in body.items():
        row = db.get(Setting, key)
        if row is None:
            row = Setting(key=key, description="Business identity used in generated reports")
            db.add(row)
        row.value = value.strip()
    audit(db, user.id, "business_settings_changed", "business_settings", "profile", fields=sorted(body))
    db.commit()
    return _business_profile(db)


@router.post("/business-settings/logo")
async def upload_business_logo(file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(require("Administrator"))):
    from base64 import b64encode
    allowed_types = {"image/png", "image/jpeg"}
    if file.content_type not in allowed_types:
        raise HTTPException(415, "Upload a PNG or JPEG logo")
    content = await file.read(2 * 1024 * 1024 + 1)
    if not content or len(content) > 2 * 1024 * 1024:
        raise HTTPException(413, "Logo must be smaller than 2 MB")
    # Verify actual image type from signature rather than trusting the browser MIME type.
    valid = content.startswith(b"\x89PNG\r\n\x1a\n") if file.content_type == "image/png" else content.startswith(b"\xff\xd8\xff")
    if not valid:
        raise HTTPException(415, "The file contents do not match a PNG or JPEG image")
    for key, value in (("business_logo_data", b64encode(content).decode("ascii")), ("business_logo_type", file.content_type)):
        row = db.get(Setting, key)
        if row is None:
            row = Setting(key=key, description="Business logo for report branding")
            db.add(row)
        row.value = value
    audit(db, user.id, "business_logo_updated", "business_settings", "logo", size_bytes=len(content), media_type=file.content_type)
    db.commit()
    return {"ok": True, "media_type": file.content_type}


def _r(x: Recommendation) -> dict:
    return {c: getattr(x, c) for c in ("id", "rule_key", "entity_type", "entity_name", "as_of", "title", "what_happened", "evidence", "why_it_matters", "action", "priority",
                                      "confidence_note", "metric", "threshold", "status", "assignee_id", "outcome", "created_at", "updated_at")} | {
        "impact_kes": None if x.impact_kes is None else float(x.impact_kes)}


@router.post("/recommendations/generate")
def generate(f=Depends(get_filters), db: Session = Depends(get_db), _: User = Depends(require(*ANALYSTS)), __: User = Depends(unscoped)):
    return recs.generate(db, f)


@router.get("/recommendations")
def list_recs(status: str | None = None, priority: str | None = None, db: Session = Depends(get_db), _: User = Depends(unscoped), limit: int = Query(200, le=500)):
    q = db.query(Recommendation)
    if status:
        q = q.filter(Recommendation.status == status)
    if priority:
        q = q.filter(Recommendation.priority == priority)
    order = {"High": 0, "Medium": 1, "Low": 2}
    items = sorted(q.order_by(Recommendation.id.desc()).limit(limit).all(), key=lambda x: (order.get(x.priority, 3), -(float(x.impact_kes or 0))))
    return {"items": [_r(x) for x in items]}


@router.get("/recommendations/{rid}")
def get_rec(rid: int, db: Session = Depends(get_db), _: User = Depends(unscoped)):
    x = db.get(Recommendation, rid)
    if not x:
        raise HTTPException(404, "Not found")
    ev = db.query(RecommendationEvent).filter_by(recommendation_id=rid).order_by(RecommendationEvent.id).all()
    return {**_r(x), "history": [{"action": e.action, "note": e.note, "user_id": e.user_id, "at": e.created_at} for e in ev]}


class RecPatch(BaseModel):
    status: str | None = None
    assignee_id: int | None = None
    note: str | None = None
    outcome: str | None = None


@router.patch("/recommendations/{rid}")
def patch_rec(rid: int, body: RecPatch, db: Session = Depends(get_db), user: User = Depends(require(*ANALYSTS))):
    x = db.get(Recommendation, rid)
    if not x:
        raise HTTPException(404, "Not found")
    if body.status:
        if body.status not in REC_STATUS:
            raise HTTPException(422, f"status must be one of {REC_STATUS}")
        db.add(RecommendationEvent(recommendation_id=rid, user_id=user.id, action=f"status:{x.status}->{body.status}", note=body.note))
        x.status = body.status
    if body.assignee_id is not None:
        db.add(RecommendationEvent(recommendation_id=rid, user_id=user.id, action=f"assigned:{body.assignee_id}", note=body.note))
        x.assignee_id = body.assignee_id
    if body.outcome is not None:
        db.add(RecommendationEvent(recommendation_id=rid, user_id=user.id, action="outcome", note=body.outcome))
        x.outcome = body.outcome
    if body.note and not (body.status or body.assignee_id is not None or body.outcome is not None):
        db.add(RecommendationEvent(recommendation_id=rid, user_id=user.id, action="note", note=body.note))
    db.commit()
    return _r(x)


@router.post("/reports/generate")
def generate_report(f=Depends(get_filters), db: Session = Depends(get_db), user: User = Depends(require("Administrator", "Management", "Finance")), __: User = Depends(unscoped)):
    try:
        run = reports.generate_report(db, f, user.id)
    except reports.ReportBlocked as e:
        raise HTTPException(409, {"code": "report_blocked", "message": "Official publication is blocked by policy.", "reasons": e.reasons})
    audit(db, user.id, "report_generated", "report", run.id, status=run.status)
    db.commit()
    return {"id": run.id, "status": run.status, "reasons": run.reasons}


@router.get("/reports")
def list_reports(db: Session = Depends(get_db), _: User = Depends(unscoped)):
    return [{"id": r.id, "as_of": r.as_of, "period_start": r.period_start, "period_end": r.period_end, "status": r.status, "reasons": r.reasons, "created_at": r.created_at}
            for r in db.query(ReportRun).order_by(ReportRun.id.desc()).limit(50)]


@router.get("/reports/{rid}")
def get_report(rid: int, db: Session = Depends(get_db), _: User = Depends(unscoped)):
    r = db.get(ReportRun, rid)
    if not r:
        raise HTTPException(404, "Report not found")
    return {"id": r.id, "status": r.status, "reasons": r.reasons, "payload": r.payload, "created_at": r.created_at}


@router.get("/reports/{rid}/download")
def download_report(rid: int, format: str = Query("pdf", pattern="^(pdf|xlsx)$"), db: Session = Depends(get_db), user: User = Depends(require(*ANALYSTS)),
                    __: User = Depends(unscoped)):
    r = db.get(ReportRun, rid)
    path = None if not r else (r.pdf_path if format == "pdf" else r.xlsx_path)
    if not path or not os.path.exists(path):
        raise HTTPException(404, "Report file not found")
    audit(db, user.id, "report_download", "report", rid, format=format)
    db.commit()
    return FileResponse(path, filename=f"bulwark_report_{rid}{'_PROVISIONAL' if r.status == 'provisional' else ''}.{format}")


# ---- settings & audit (administrator)
class SettingIn(BaseModel):
    value: object


@router.get("/settings")
def get_settings_(db: Session = Depends(get_db), _: User = Depends(require("Administrator"))):
    return [{"key": s.key, "value": s.value, "description": s.description} for s in db.query(Setting).order_by(Setting.key)]


@router.put("/settings/{key}")
def put_setting(key: str, body: SettingIn, db: Session = Depends(get_db), user: User = Depends(require("Administrator"))):
    if key not in DEFAULTS:
        raise HTTPException(404, "Unknown setting")
    default = DEFAULTS[key][0]
    if type(body.value) is not type(default) and not (isinstance(default, (int, float)) and isinstance(body.value, (int, float)) and not isinstance(body.value, bool)):
        raise HTTPException(422, f"Expected a value of type {type(default).__name__}")
    s = db.get(Setting, key)
    old = s.value
    s.value = body.value
    audit(db, user.id, "setting_changed", "setting", key, old=str(old)[:200], new=str(body.value)[:200])
    db.commit()
    return {"key": key, "value": s.value}


@router.get("/audit")
def audit_log(action: str | None = None, page: int = 1, size: int = Query(100, le=500), db: Session = Depends(get_db), _: User = Depends(require("Administrator"))):
    q = db.query(AuditEvent)
    if action:
        q = q.filter(AuditEvent.action == action)
    return {"total": q.count(), "items": [{"id": a.id, "user_id": a.user_id, "action": a.action, "entity": a.entity, "entity_id": a.entity_id, "detail": a.detail, "at": a.created_at}
                                           for a in q.order_by(AuditEvent.id.desc()).offset((page - 1) * size).limit(size)]}


@router.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "ok"}
    except Exception:
        log.exception("health check failed")
        raise HTTPException(503, {"status": "degraded", "database": "unreachable"})
