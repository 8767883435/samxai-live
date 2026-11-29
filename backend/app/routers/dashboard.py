from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import DONE_STATUSES, PENDING_STATUSES, ActivityLog, Drawing, User, utcnow
from ..security import current_user

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(db: Session = Depends(get_db), _: User = Depends(current_user)):
    count = lambda *where: db.scalar(select(func.count(Drawing.id)).where(*where)) or 0
    accuracy = db.scalar(select(func.avg(Drawing.extraction_accuracy)).where(Drawing.extraction_accuracy.is_not(None)))

    today = utcnow().date()
    start = today - timedelta(days=6)
    logs = db.scalars(select(ActivityLog).where(ActivityLog.created_at >= start)).all()
    per_day = {(start + timedelta(days=i)).isoformat(): 0 for i in range(7)}
    for row in logs:
        key = row.created_at.date().isoformat()
        if key in per_day:
            per_day[key] += 1

    month_ago = utcnow() - timedelta(days=30)
    by_user = db.execute(
        select(User.username, User.full_name, User.role, func.count(ActivityLog.id))
        .join(ActivityLog, ActivityLog.user_id == User.id)
        .where(ActivityLog.created_at >= month_ago)
        .group_by(User.id).order_by(func.count(ActivityLog.id).desc()).limit(8)
    ).all()

    recent = db.scalars(select(ActivityLog).order_by(ActivityLog.id.desc()).limit(10)).all()
    return {
        "totals": {
            "drawings": count(),
            "pending_verification": count(Drawing.status.in_(PENDING_STATUSES)),
            "ballooned": count(Drawing.status.in_(DONE_STATUSES)),
            "inspection_plans": count(Drawing.has_inspection_plan.is_(True)),
            "revisions": count(Drawing.revision_of_id.is_not(None)),
            "extraction_accuracy": round(accuracy, 1) if accuracy is not None else None,
        },
        "activity_by_day": [{"date": d, "count": c} for d, c in per_day.items()],
        "activity_by_user": [{"username": u, "full_name": n, "role": r, "count": c} for u, n, r, c in by_user],
        "recent": [{"id": r.id, "action": r.action, "detail": r.detail,
                    "user": r.user.username if r.user else "system",
                    "at": r.created_at.isoformat() + "Z"} for r in recent],
    }
