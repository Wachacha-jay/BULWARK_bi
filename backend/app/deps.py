import datetime as dt

from fastapi import Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .db import get_db
from .models import User
from .security import current_user
from .services.metrics import Filters, resolve


def get_filters(date_from: dt.date | None = Query(None), date_to: dt.date | None = Query(None), region: str | None = Query(None),
                salesperson: str | None = Query(None), product: str | None = Query(None), as_of: dt.date | None = Query(None),
                user: User = Depends(current_user), db: Session = Depends(get_db)) -> Filters:
    f = Filters(date_from=date_from, date_to=date_to, region=region or None, salesperson=salesperson or None, product=product or None, as_of=as_of)
    if user.salesperson_scope:  # row-level scoping: this user only ever sees their own portfolio
        f.salesperson = user.salesperson_scope
    return resolve(db, f)


def unscoped(user: User = Depends(current_user)) -> User:
    if user.salesperson_scope:
        raise HTTPException(403, "Your account is restricted to your own sales portfolio")
    return user
