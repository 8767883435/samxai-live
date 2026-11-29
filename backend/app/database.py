from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import DATABASE_URL

_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def migrate_schema():
    """Safely add columns to existing SQLite/PostgreSQL databases."""
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    if "drawings" in tables:
        cols = {c["name"] for c in insp.get_columns("drawings")}
        additions = {
            "original_filename": "VARCHAR(260) DEFAULT ''",
            "mime_type": "VARCHAR(80) DEFAULT ''",
            "file_size_bytes": "INTEGER DEFAULT 0",
            "page_count": "INTEGER DEFAULT 1",
            "notes": "TEXT DEFAULT ''",
            "balloon_size": "INTEGER DEFAULT 26",
            "template_path": "VARCHAR(400) DEFAULT ''",
            "template_filename": "VARCHAR(260) DEFAULT ''",
            "revision_approved": "BOOLEAN DEFAULT 0",
            "revision_approved_by": "INTEGER",
            "revision_approved_at": "DATETIME",
            "updated_at": "DATETIME",
        }
        with engine.begin() as conn:
            for col, ddl in additions.items():
                if col not in cols:
                    conn.execute(text(f"ALTER TABLE drawings ADD COLUMN {col} {ddl}"))

    if "drawing_dimensions" in tables:
        dcols = {c["name"] for c in insp.get_columns("drawing_dimensions")}
        d_additions = {
            "quantity": "INTEGER DEFAULT 1",
            "balloon_x": "FLOAT",
            "balloon_y": "FLOAT",
            "tol_source": "VARCHAR(80) DEFAULT ''",
            "min_limit": "FLOAT",
            "max_limit": "FLOAT",
        }
        with engine.begin() as conn:
            for col, ddl in d_additions.items():
                if col not in dcols:
                    conn.execute(text(f"ALTER TABLE drawing_dimensions ADD COLUMN {col} {ddl}"))
