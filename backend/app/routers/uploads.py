import logging
import os

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal, get_db
from ..deps import unscoped
from ..ingest.pipeline import UploadError, batch_status, commit_file, process_file, register_upload
from ..models import Issue, SourceFile, StagedRow, UploadBatch, User
from ..security import WRITERS, require
from ..services.metrics import resolve, Filters
from ..services.settings import load_cfg

log = logging.getLogger("uploads")
router = APIRouter(prefix="/api", tags=["uploads"])
TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "templates")
TEMPLATES = {"sales": "Bulwark_Template_1_Sales.xlsx", "expenses": "Bulwark_Template_2_Expenses.xlsx", "payments": "Bulwark_Template_3_Payments.xlsx",
             "credit": "Bulwark_Template_4_Credit_Repayment.xlsx"}


def _file(f: SourceFile) -> dict:
    dur = (f.finished_at - f.started_at).total_seconds() if f.finished_at and f.started_at else None
    return {"id": f.id, "batch_id": f.batch_id, "dataset": f.dataset, "filename": f.filename, "status": f.status, "progress": f.progress, "counts": f.counts,
            "error": f.error_message, "attempts": f.attempts, "period_start": f.period_start, "period_end": f.period_end, "uploaded_at": f.uploaded_at,
            "committed_at": f.committed_at, "duration_s": dur, "size_bytes": f.size_bytes}


def run_processing(file_id: int):
    """Background job entry point: own DB session; failures are persisted on the file, never raised to the client."""
    with SessionLocal() as db:
        process_file(db, file_id)


@router.post("/uploads", status_code=202)
async def upload(background: BackgroundTasks, file: UploadFile = File(...), dataset: str = Form("auto"), batch_id: int | None = Form(None),
                 label: str | None = Form(None), db: Session = Depends(get_db), user: User = Depends(require(*WRITERS))):
    content = await file.read(get_settings().max_upload_mb * 1024 * 1024 + 1)
    try:
        f = register_upload(db, content, file.filename or "upload.xlsx", dataset, batch_id, label, user.id)
    except UploadError as e:
        raise HTTPException(e.status, {"code": e.code, "message": e.message})
    if get_settings().process_inline:
        run_processing(f.id)
        db.refresh(f)
    else:
        background.add_task(run_processing, f.id)
    return _file(f)


@router.get("/uploads")
def list_uploads(db: Session = Depends(get_db), _: User = Depends(unscoped), limit: int = Query(100, le=500)):
    return [_file(f) for f in db.query(SourceFile).order_by(SourceFile.id.desc()).limit(limit)]


@router.get("/uploads/{fid}")
def get_upload(fid: int, db: Session = Depends(get_db), _: User = Depends(unscoped)):
    f = db.get(SourceFile, fid)
    if not f:
        raise HTTPException(404, "File not found")
    sev = {k: n for k, n in db.query(Issue.severity, func.count()).filter(Issue.file_id == fid).group_by(Issue.severity)}
    return {**_file(f), "issues_by_severity": sev}


@router.get("/uploads/{fid}/preview")
def preview(fid: int, status: str | None = None, page: int = 1, size: int = Query(50, le=200), db: Session = Depends(get_db), _: User = Depends(unscoped)):
    q = db.query(StagedRow).filter(StagedRow.file_id == fid)
    if status:
        q = q.filter(StagedRow.status == status)
    total = q.count()
    rows = q.order_by(StagedRow.id).offset((page - 1) * size).limit(size).all()
    return {"total": total, "page": page, "items": [{"id": r.id, "sheet": r.sheet, "row_no": r.row_no, "status": r.status, "imported": r.imported, "data": r.data,
                                                      "messages": r.messages} for r in rows]}


class CommitIn(BaseModel):
    include_warnings: bool = False
    replace_snapshot: bool = False
    note: str | None = None


@router.post("/uploads/{fid}/commit")
def commit(fid: int, body: CommitIn, db: Session = Depends(get_db), user: User = Depends(require(*WRITERS))):
    if body.include_warnings and not (body.note or "").strip():
        raise HTTPException(422, "A note is required to import rows that carry warnings (it is stored in the audit trail).")
    try:
        f = commit_file(db, fid, user.id, body.include_warnings, body.replace_snapshot, body.note)
    except UploadError as e:
        raise HTTPException(e.status, {"code": e.code, "message": e.message})
    _post_commit(db, f, user.id)
    return _file(f)


def _post_commit(db: Session, f: SourceFile, user_id: int):
    """Refresh derived outputs only after a successful commit. Failures here never undo the import."""
    try:
        from ..services import recommendations, reports
        cfg = load_cfg(db)
        flt = resolve(db, Filters(cfg=cfg))
        recommendations.generate(db, flt)
        batch = db.get(UploadBatch, f.batch_id)
        if get_settings().auto_report and batch_status(db, batch, cfg)["complete"]:
            reports.generate_report(db, flt, user_id)
    except Exception:
        db.rollback()
        log.exception("post-commit refresh failed (import itself is committed)")


@router.post("/uploads/{fid}/retry", status_code=202)
def retry(fid: int, background: BackgroundTasks, db: Session = Depends(get_db), _: User = Depends(require(*WRITERS))):
    f = db.get(SourceFile, fid)
    if not f or f.status != "failed":
        raise HTTPException(409, "Only failed files can be retried")
    if get_settings().process_inline:
        run_processing(fid)
    else:
        background.add_task(run_processing, fid)
    return {"queued": True}


@router.get("/batches")
def batches(db: Session = Depends(get_db), _: User = Depends(unscoped)):
    cfg = load_cfg(db)
    out = []
    for b in db.query(UploadBatch).order_by(UploadBatch.id.desc()).limit(50):
        out.append({"id": b.id, "label": b.label, "created_at": b.created_at, **batch_status(db, b, cfg), "files": [_file(x) for x in b.files]})
    return out


@router.get("/templates")
def templates():
    return [{"dataset": k, "filename": v} for k, v in TEMPLATES.items()]


@router.get("/templates/{dataset}")
def template_download(dataset: str):
    name = TEMPLATES.get(dataset)
    if not name:
        raise HTTPException(404, "Unknown template")
    return FileResponse(os.path.join(TEMPLATE_DIR, name), filename=name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
