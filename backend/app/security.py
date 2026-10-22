import datetime as dt
import time
from collections import defaultdict

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import User

ROLES = ("Administrator", "Management", "Finance", "Sales Manager", "Read-only Analyst")
bearer = HTTPBearer(auto_error=False)


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode()[:72], bcrypt.gensalt(rounds=12)).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode()[:72], hashed.encode())
    except ValueError:
        return False


def make_token(user: User) -> str:
    s = get_settings()
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=s.access_token_minutes)
    return jwt.encode({"sub": str(user.id), "role": user.role, "exp": exp}, s.secret_key, algorithm="HS256")


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> User:
    if not creds:
        raise HTTPException(401, "Not authenticated")
    try:
        payload = jwt.decode(creds.credentials, get_settings().secret_key, algorithms=["HS256"])
        user = db.get(User, int(payload["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(401, "Invalid or expired token")
    if not user or not user.is_active:
        raise HTTPException(401, "User inactive")
    return user


def require(*roles: str):
    """Server-side authorisation. Usage: Depends(require('Administrator','Finance'))."""
    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(403, "Your role is not permitted to do this")
        return user
    return dep


ALL_ROLES = ROLES
WRITERS = ("Administrator", "Finance")            # upload, commit, resolve issues
ANALYSTS = ("Administrator", "Management", "Finance", "Sales Manager")  # recommendations, exports, reports

_fails: dict[str, list[float]] = defaultdict(list)


def check_login_rate(key: str) -> None:
    s = get_settings()
    now = time.time()
    _fails[key] = [t for t in _fails[key] if now - t < s.login_window_seconds]
    if len(_fails[key]) >= s.login_max_failures:
        raise HTTPException(429, "Too many failed logins. Try again later.")


def record_login_failure(key: str) -> None:
    _fails[key].append(time.time())


def clear_login_failures(key: str) -> None:
    _fails.pop(key, None)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "-"
