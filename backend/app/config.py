import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("QLENS_DATA_DIR", BASE_DIR / "data"))
BACKUP_DIR = DATA_DIR / "backups"
UPLOAD_DIR = DATA_DIR / "uploads"
TEMPLATE_DIR = DATA_DIR / "templates"
for _d in (DATA_DIR, BACKUP_DIR, UPLOAD_DIR, TEMPLATE_DIR):
    _d.mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(DATA_DIR / 'qlens.db').as_posix()}")


def _secret() -> str:
    env = os.getenv("QLENS_SECRET_KEY")
    if env:
        return env
    f = DATA_DIR / ".secret_key"
    if not f.exists():
        f.write_text(secrets.token_hex(32))
    return f.read_text().strip()


SECRET_KEY = _secret()
TOKEN_HOURS = int(os.getenv("QLENS_TOKEN_HOURS", "12"))
MAX_UPLOAD_MB = int(os.getenv("QLENS_MAX_UPLOAD_MB", "50"))
ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff"}
