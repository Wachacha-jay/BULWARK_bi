from sqlalchemy.orm import Session

from .models import AuditEvent


def audit(db: Session, user_id: int | None, action: str, entity: str | None = None, entity_id=None, **detail) -> None:
    """Record a sensitive action. `detail` must never contain secrets or full financial records."""
    db.add(AuditEvent(user_id=user_id, action=action, entity=entity, entity_id=None if entity_id is None else str(entity_id), detail=detail))
