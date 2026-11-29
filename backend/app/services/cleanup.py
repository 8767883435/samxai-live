import ctypes
import gc
import os
import pathlib
import sys
import tempfile
import time

BASE_DIR = pathlib.Path(__file__).resolve().parents[2]
TEMP_DIRS = [
    BASE_DIR / "data" / "exports",
    BASE_DIR / "data" / "temp",
    BASE_DIR / "data" / "tmp",
    BASE_DIR / "exports",
    BASE_DIR / "temp",
    BASE_DIR / "tmp",
]
UPLOAD_DIRS = [
    BASE_DIR / "data" / "uploads",
    BASE_DIR / "uploads",
    BASE_DIR / "storage",
]

env_upload = os.getenv("UPLOAD_DIR")
if env_upload:
    UPLOAD_DIRS.insert(0, pathlib.Path(env_upload))


def free_ram() -> None:
    gc.collect()
    if sys.platform.startswith("linux"):
        try:
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except Exception:
            pass


def _prune_dir(folder: pathlib.Path, max_age_sec: int, keep_latest: int = 0) -> int:
    if not folder.exists() or not folder.is_dir():
        return 0
    now = time.time()
    files = [p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() != ".db"]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    removed = 0
    for idx, fpath in enumerate(files):
        if idx < keep_latest:
            continue
        try:
            if now - fpath.stat().st_mtime >= max_age_sec:
                fpath.unlink(missing_ok=True)
                removed += 1
        except Exception:
            pass
    for dpath in sorted([d for d in folder.rglob("*") if d.is_dir()], reverse=True):
        try:
            if not any(dpath.iterdir()):
                dpath.rmdir()
        except Exception:
            pass
    return removed


def _prune_system_tmp(max_age_sec: int = 5) -> int:
    tmp_root = pathlib.Path(tempfile.gettempdir())
    if not tmp_root.exists():
        return 0
    now = time.time()
    removed = 0
    exts = {".pdf", ".xlsx", ".xls", ".png", ".jpg", ".jpeg"}
    for fpath in tmp_root.iterdir():
        if not fpath.is_file() or fpath.suffix.lower() not in exts:
            continue
        try:
            if now - fpath.stat().st_mtime >= max_age_sec:
                fpath.unlink(missing_ok=True)
                removed += 1
        except Exception:
            pass
    return removed


def purge_storage(temp_age_sec: int = 3, upload_age_sec: int = 60, keep_uploads: int = 1) -> None:
    for tdir in TEMP_DIRS:
        _prune_dir(tdir, max_age_sec=temp_age_sec, keep_latest=0)
    _prune_system_tmp(max_age_sec=temp_age_sec)
    for udir in UPLOAD_DIRS:
        _prune_dir(udir, max_age_sec=upload_age_sec, keep_latest=keep_uploads)
    free_ram()


def run_cleanup(*args, **kwargs):
    """Automatic deletion is disabled; uploaded files remain saved until explicitly deleted by the user."""
    return {"deleted_files": 0, "auto_delete_disabled": True}
