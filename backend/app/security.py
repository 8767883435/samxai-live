import hashlib
import hmac
import os
import time
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import SECRET_KEY, TOKEN_HOURS
from .database import get_db
from .models import ActivityLog, User

_ITER = 240_000
bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITER)
    return f"pbkdf2${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), _ITER)
        return hmac.compare_digest(dk.hex(), digest)
    except ValueError:
        return False


def create_token(user: User) -> str:
    exp = datetime.now(timezone.utc) + timedelta(hours=TOKEN_HOURS)
    return jwt.encode({"sub": str(user.id), "role": user.role, "exp": exp}, SECRET_KEY, algorithm="HS256")


def current_user(creds: HTTPAuthorizationCredentials = Depends(bearer), db: Session = Depends(get_db)) -> User:
    if not creds:
        raise HTTPException(401, "Sign in to continue.")
    try:
        data = jwt.decode(creds.credentials, SECRET_KEY, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Your session has expired. Sign in again.")
    user = db.get(User, int(data["sub"]))
    if not user or not user.is_active:
        raise HTTPException(401, "This account is disabled.")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Only an Admin can do this.")
    return user


def log_activity(db: Session, user: User | None, action: str, detail: str = "") -> None:
    db.add(ActivityLog(user_id=user.id if user else None, action=action, detail=detail))
    db.commit()


_fails: dict[str, list[float]] = {}


def check_lockout(username: str) -> None:
    now = time.time()
    recent = [t for t in _fails.get(username, []) if now - t < 300]
    _fails[username] = recent
    if len(recent) >= 5:
        raise HTTPException(429, "Too many failed sign-ins. Wait 5 minutes and try again.")


def record_failure(username: str) -> None:
    _fails.setdefault(username, []).append(time.time())


def clear_failures(username: str) -> None:
    _fails.pop(username, None)
