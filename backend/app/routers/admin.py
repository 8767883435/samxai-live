import sqlite3
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..config import BACKUP_DIR
from ..database import engine, get_db
from ..models import User
from ..security import log_activity, require_admin

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _list():
    files = sorted(BACKUP_DIR.glob("qlens-*.db"), reverse=True)
    return [{"name": f.name, "size_kb": round(f.stat().st_size / 1024, 1),
             "created": datetime.fromtimestamp(f.stat().st_mtime).isoformat()} for f in files]


@router.get("/backups")
def list_backups(_: User = Depends(require_admin)):
    return _list()


@router.post("/backups", status_code=201)
def create_backup(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    if engine.url.get_backend_name() != "sqlite":
        raise HTTPException(400, "Backups from here support SQLite only. For PostgreSQL, use pg_dump.")
    target = BACKUP_DIR / f"qlens-{datetime.now():%Y%m%d-%H%M%S}.db"
    src = sqlite3.connect(engine.url.database)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    log_activity(db, admin, "backup_created", target.name)
    return {"name": target.name}


@router.get("/backups/{name}")
def download_backup(name: str, _: User = Depends(require_admin)):
    path = (BACKUP_DIR / name).resolve()
    if path.parent != BACKUP_DIR.resolve() or not path.is_file():
        raise HTTPException(404, "Backup not found.")
    return FileResponse(path, filename=path.name)
