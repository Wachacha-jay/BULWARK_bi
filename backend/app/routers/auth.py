from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..models import User
from ..security import (ROLES, check_login_rate, clear_login_failures, client_ip, current_user, hash_password, make_token, record_login_failure,
                        require, verify_password)

router = APIRouter(prefix="/api", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str


class UserIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    full_name: str = ""
    password: str = Field(min_length=10, max_length=128)
    role: str
    salesperson_scope: str | None = None


class UserPatch(BaseModel):
    full_name: str | None = None
    role: str | None = None
    is_active: bool | None = None
    password: str | None = Field(None, min_length=10, max_length=128)
    salesperson_scope: str | None = None


def _u(u: User) -> dict:
    return {"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role, "salesperson_scope": u.salesperson_scope, "is_active": u.is_active}


@router.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    key = f"{client_ip(request)}:{body.email.lower()}"
    check_login_rate(key)
    u = db.query(User).filter(User.email == body.email.lower()).first()
    if not u or not u.is_active or not verify_password(body.password, u.password_hash):
        record_login_failure(key)
        audit(db, u.id if u else None, "login_failed", "user", body.email.lower()[:80])
        db.commit()
        raise HTTPException(401, "Invalid email or password")
    clear_login_failures(key)
    audit(db, u.id, "login", "user", u.id)
    db.commit()
    return {"access_token": make_token(u), "token_type": "bearer", "user": _u(u)}


@router.get("/auth/me")
def me(user: User = Depends(current_user)):
    return _u(user)


@router.get("/users")
def list_users(db: Session = Depends(get_db), _: User = Depends(require("Administrator"))):
    return [_u(u) for u in db.query(User).order_by(User.id)]


@router.post("/users", status_code=201)
def create_user(body: UserIn, db: Session = Depends(get_db), admin: User = Depends(require("Administrator"))):
    if body.role not in ROLES:
        raise HTTPException(422, f"role must be one of {ROLES}")
    if db.query(User).filter(User.email == body.email.lower()).first():
        raise HTTPException(409, "Email already registered")
    u = User(email=body.email.lower(), full_name=body.full_name, role=body.role, password_hash=hash_password(body.password), salesperson_scope=body.salesperson_scope)
    db.add(u)
    db.flush()
    audit(db, admin.id, "user_created", "user", u.id, role=u.role)
    db.commit()
    return _u(u)


@router.patch("/users/{uid}")
def patch_user(uid: int, body: UserPatch, db: Session = Depends(get_db), admin: User = Depends(require("Administrator"))):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "User not found")
    data = body.model_dump(exclude_unset=True)
    if "role" in data and data["role"] not in ROLES:
        raise HTTPException(422, f"role must be one of {ROLES}")
    if data.get("is_active") is False and u.id == admin.id:
        raise HTTPException(400, "You cannot deactivate yourself")
    if "password" in data:
        u.password_hash = hash_password(data.pop("password"))
    for k, v in data.items():
        setattr(u, k, v)
    audit(db, admin.id, "user_updated", "user", u.id, fields=sorted(body.model_dump(exclude_unset=True)))
    db.commit()
    return _u(u)
