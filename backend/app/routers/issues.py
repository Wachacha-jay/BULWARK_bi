from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import unscoped
from ..ingest.entities import merge_customers, similarity
from ..models import Customer, Issue, IssueEvent, User
from ..security import WRITERS, require

router = APIRouter(prefix="/api", tags=["data-quality"])
STATUSES = ("open", "under_review", "resolved", "accepted", "rejected")


def _i(i: Issue) -> dict:
    return {c: getattr(i, c) for c in ("id", "file_id", "batch_id", "dataset", "sheet", "row_no", "column", "category", "severity", "observed", "expected",
                                      "explanation", "impact", "recommendation", "status", "assignee_id", "resolution_note", "created_at", "updated_at")}


@router.get("/issues")
def list_issues(status: str | None = None, severity: str | None = None, category: str | None = None, file_id: int | None = None,
                assignee_id: int | None = None, page: int = 1, size: int = Query(50, le=200), db: Session = Depends(get_db), _: User = Depends(unscoped)):
    q = db.query(Issue)
    for col, v in ((Issue.status, status), (Issue.severity, severity), (Issue.category, category), (Issue.file_id, file_id), (Issue.assignee_id, assignee_id)):
        if v is not None:
            q = q.filter(col == v)
    total = q.count()
    order = case((Issue.severity == "Critical", 0), (Issue.severity == "High", 1), (Issue.severity == "Medium", 2), else_=3)
    items = q.order_by(order, Issue.id.desc()).offset((page - 1) * size).limit(size).all()
    return {"total": total, "page": page, "items": [_i(i) for i in items]}


@router.get("/issues/{iid}")
def get_issue(iid: int, db: Session = Depends(get_db), _: User = Depends(unscoped)):
    i = db.get(Issue, iid)
    if not i:
        raise HTTPException(404, "Issue not found")
    ev = db.query(IssueEvent).filter_by(issue_id=iid).order_by(IssueEvent.id).all()
    return {**_i(i), "history": [{"action": e.action, "note": e.note, "user_id": e.user_id, "at": e.created_at} for e in ev]}


class IssuePatch(BaseModel):
    status: str | None = None
    note: str | None = None
    assignee_id: int | None = None


@router.patch("/issues/{iid}")
def patch_issue(iid: int, body: IssuePatch, db: Session = Depends(get_db), user: User = Depends(require(*WRITERS))):
    i = db.get(Issue, iid)
    if not i:
        raise HTTPException(404, "Issue not found")
    if body.status:
        if body.status not in STATUSES:
            raise HTTPException(422, f"status must be one of {STATUSES}")
        if body.status in ("resolved", "accepted", "rejected") and not (body.note or "").strip():
            raise HTTPException(422, "A reason is required to resolve, accept or reject an issue.")
        db.add(IssueEvent(issue_id=iid, user_id=user.id, action=f"status:{i.status}->{body.status}", note=body.note))
        i.status = body.status
        if body.status in ("resolved", "accepted", "rejected"):
            i.resolution_note = body.note
        audit(db, user.id, "issue_status", "issue", iid, to=body.status, severity=i.severity)
    if body.assignee_id is not None:
        db.add(IssueEvent(issue_id=iid, user_id=user.id, action=f"assigned:{body.assignee_id}", note=body.note))
        i.assignee_id = body.assignee_id
    elif body.note and not body.status:
        db.add(IssueEvent(issue_id=iid, user_id=user.id, action="comment", note=body.note))
    db.commit()
    return _i(i)


@router.get("/customers/review")
def customers_to_review(db: Session = Depends(get_db), _: User = Depends(unscoped)):
    flagged = db.query(Customer).filter(Customer.needs_review.is_(True)).all()
    out = []
    for c in flagged:
        cand = sorted(((similarity(c.name_key, o.name_key), o) for o in db.query(Customer).all() if o.id != c.id), key=lambda t: -t[0])[:3]
        out.append({"id": c.id, "name": c.name, "candidates": [{"id": o.id, "name": o.name, "similarity": round(s, 2)} for s, o in cand if s >= 0.6]})
    return out


class MergeIn(BaseModel):
    keep_id: int
    drop_id: int
    note: str


@router.post("/customers/merge")
def merge(body: MergeIn, db: Session = Depends(get_db), user: User = Depends(require(*WRITERS))):
    """Human-confirmed merge. The matching engine never merges by itself."""
    if not body.note.strip():
        raise HTTPException(422, "A reason is required")
    try:
        merge_customers(db, body.keep_id, body.drop_id)
    except ValueError as e:
        db.rollback()
        raise HTTPException(409, str(e))
    audit(db, user.id, "customer_merged", "customer", body.keep_id, dropped=body.drop_id, note=body.note)
    db.commit()
    return {"merged": True}


@router.post("/customers/{cid}/dismiss-review")
def dismiss_review(cid: int, db: Session = Depends(get_db), user: User = Depends(require(*WRITERS))):
    c = db.get(Customer, cid)
    if not c:
        raise HTTPException(404, "Customer not found")
    c.needs_review = False
    audit(db, user.id, "customer_review_dismissed", "customer", cid)
    db.commit()
    return {"ok": True}
