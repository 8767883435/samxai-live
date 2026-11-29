from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import ROLES, User
from ..schemas import UserCreate, UserOut, UserUpdate
from ..security import hash_password, log_activity, require_admin

router = APIRouter(prefix="/api/users", tags=["users"])


def _active_admins(db: Session) -> int:
    return db.scalar(select(func.count(User.id)).where(User.role == "admin", User.is_active.is_(True)))


@router.get("", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    return db.scalars(select(User).order_by(User.username)).all()


@router.post("", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    if body.role not in ROLES:
        raise HTTPException(400, "Role must be admin or inspector.")
    name = body.username.lower()
    if db.scalar(select(User).where(User.username == name)):
        raise HTTPException(409, "That username is already taken.")
    user = User(username=name, full_name=body.full_name, role=body.role,
                password_hash=hash_password(body.password), must_change_password=True)
    db.add(user)
    db.commit()
    db.refresh(user)
    log_activity(db, admin, "user_created", f"Created {user.username} ({user.role})")
    return user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserUpdate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "User not found.")
    losing_admin = user.role == "admin" and user.is_active and (
        body.role == "inspector" or body.is_active is False)
    if losing_admin and _active_admins(db) <= 1:
        raise HTTPException(400, "Keep at least one active Admin.")
    changes = []
    if body.full_name is not None:
        user.full_name = body.full_name
        changes.append("name")
    if body.role is not None:
        if body.role not in ROLES:
            raise HTTPException(400, "Role must be admin or inspector.")
        user.role = body.role
        changes.append(f"role={body.role}")
    if body.is_active is not None:
        user.is_active = body.is_active
        changes.append("enabled" if body.is_active else "disabled")
    if body.new_password:
        user.password_hash = hash_password(body.new_password)
        user.must_change_password = True
        changes.append("password reset")
    db.commit()
    db.refresh(user)
    log_activity(db, admin, "user_updated", f"{user.username}: {', '.join(changes) or 'no change'}")
    return user
