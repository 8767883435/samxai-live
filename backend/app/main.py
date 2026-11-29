import os as _os
_os.environ.setdefault("OMP_NUM_THREADS", "1")
_os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
_os.environ.setdefault("MKL_NUM_THREADS", "1")
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from .database import Base, SessionLocal, engine, migrate_schema
from .models import User
from .routers import admin, auth, dashboard, drawings, extraction, inspection, reports_revisions, users
from .security import hash_password, log_activity
from .services.instruments import seed_default_instruments


def seed_startup():
    with SessionLocal() as db:
        if db.scalar(select(func.count(User.id))) == 0:
            user = User(username="admin", full_name="Administrator", role="admin",
                        password_hash=hash_password("admin12345"), must_change_password=True)
            db.add(user)
            db.commit()
            log_activity(db, user, "system", "Created first Admin account")
            print("First run: sign in as admin / admin12345, then change the password.")
        seed_default_instruments(db)


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    migrate_schema()
    seed_startup()
    yield


app = FastAPI(title="Q-LENS AI", version="1.3.0", lifespan=lifespan)

from starlette.background import BackgroundTask, BackgroundTasks
from app.services.cleanup import purge_storage, free_ram

purge_storage(temp_age_sec=0, upload_age_sec=300, keep_uploads=1)

@app.middleware("http")
async def auto_cleanup_after_heavy_routes(request, call_next):
    response = await call_next(request)
    p = request.url.path.lower()
    if any(k in p for k in ("export", "pdf", "excel", "sahney", "report", "extract", "ocr")):
        task = BackgroundTask(purge_storage, temp_age_sec=3, upload_age_sec=300, keep_uploads=1)
        if response.background is None:
            response.background = task
        else:
            tasks = BackgroundTasks()
            tasks.add_task(response.background)
            tasks.add_task(task)
            response.background = tasks
    return response
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
for r in (
    auth.router,
    users.router,
    dashboard.router,
    admin.router,
    drawings.router,
    extraction.router,
    inspection.router,
    reports_revisions.router,
):
    app.include_router(r)


@app.get("/api/health")
def health():
    return {"status": "ok", "phase": 8, "complete": True}


DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        target = (DIST / path).resolve()
        if path and target.is_file() and DIST.resolve() in target.parents:
            return FileResponse(target)
        return FileResponse(DIST / "index.html")
