from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User
from ..schemas import LoginIn, PasswordChange, UserOut
from ..security import (check_lockout, clear_failures, create_token, current_user, hash_password,
                        log_activity, record_failure, verify_password)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    name = body.username.strip().lower()
    check_lockout(name)
    user = db.scalar(select(User).where(User.username == name))
    if not user or not verify_password(body.password, user.password_hash):
        record_failure(name)
        raise HTTPException(401, "Username or password is incorrect.")
    if not user.is_active:
        raise HTTPException(403, "This account is disabled. Ask an Admin to enable it.")
    clear_failures(name)
    log_activity(db, user, "login", "Signed in")
    return {"token": create_token(user), "user": UserOut.model_validate(user)}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.post("/change-password")
def change_password(body: PasswordChange, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect.")
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    db.commit()
    log_activity(db, user, "password_changed", "Changed own password")
    return {"ok": True}
