"""Engine, sessions and persisted application settings."""
from __future__ import annotations

import sqlite3
from contextlib import closing

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from backend.core.config import DB_PATH, ProcessConfig, default_config
from backend.database.models import Base, Setting


def _take_over() -> None:
    """Before version 1.2 the database file had another name. An existing one is renamed, so nothing that was stored is lost."""
    found = []
    for path in [] if DB_PATH.exists() else sorted(DB_PATH.parent.glob("*.db")):
        try:
            with closing(sqlite3.connect(path)) as con:
                if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'sensor_readings'").fetchone():
                    found.append(path)
        except sqlite3.DatabaseError:
            pass  # a file of some other program
    if len(found) > 1:
        raise SystemExit(f"Several databases in {DB_PATH.parent}: {', '.join(p.name for p in found)}. Rename the one to use to {DB_PATH.name}.")
    for path in found:
        try:
            with closing(sqlite3.connect(path)) as con:
                con.execute("PRAGMA journal_mode=DELETE")  # moves the rest of the -wal file into the database; refused while someone else has it open
            path.rename(DB_PATH)
        except (sqlite3.Error, OSError) as exc:
            raise SystemExit(f"The database {path.name} cannot be renamed to {DB_PATH.name} while it is in use. Stop the platform that is still running, then start it again. Details: {exc}") from None


_take_over()
engine = create_engine(f"sqlite:///{DB_PATH.as_posix()}", connect_args={"check_same_thread": False, "timeout": 30})


@event.listens_for(engine, "connect")
def _pragmas(conn, _):
    cur = conn.cursor()
    for p in ("journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON", "busy_timeout=30000"):
        cur.execute(f"PRAGMA {p}")
    cur.close()


SessionLocal = sessionmaker(engine, expire_on_commit=False)
_watcher: sqlite3.Connection | None = None


def data_version() -> int | None:
    """A number that is different after every change of the database, whoever made it. SQLite tells this to a connection that only watches. None if it cannot be read right now."""
    global _watcher
    try:
        _watcher = _watcher or sqlite3.connect(DB_PATH, timeout=0, check_same_thread=False)
        return _watcher.execute("PRAGMA data_version").fetchone()[0]
    except sqlite3.Error:
        return None


def stop_watching() -> None:
    global _watcher
    if _watcher:
        _watcher.close()
    _watcher = None


def init_db() -> None:
    Base.metadata.create_all(engine)
    _upgrade()


def _upgrade() -> None:
    """Give databases from earlier versions the columns and indexes they lack. New columns are always optional; stored data stays as it is."""
    found = inspect(engine)
    for table in Base.metadata.sorted_tables:
        columns, indexes = {c["name"] for c in found.get_columns(table.name)}, {i["name"] for i in found.get_indexes(table.name)}
        new_columns, new_indexes = [c for c in table.columns if c.name not in columns], [i for i in table.indexes if i.name not in indexes]
        if new_columns or new_indexes:
            with engine.begin() as conn:
                for c in new_columns:
                    conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN "{c.name}" {c.type.compile(engine.dialect)}'))
                for i in new_indexes:
                    i.create(conn)


def get_db():
    with SessionLocal() as db:
        yield db


def get_setting(db: Session, key: str, default=None):
    row = db.get(Setting, key)
    return row.value["v"] if row else default


def set_setting(db: Session, key: str, value) -> None:
    db.merge(Setting(key=key, value={"v": value}))
    db.commit()


def load_config(db: Session) -> ProcessConfig:
    saved = get_setting(db, "process_config")
    return ProcessConfig(**saved) if saved else default_config()


LIVE = {"refresh_seconds": 5, "notify_severity": "high"}


def live_settings(db: Session) -> dict:
    """How often live pages ask for news, and from which severity on an anomaly pops up."""
    return LIVE | (get_setting(db, "live") or {})


def active_scope(db: Session) -> str:
    return "demo" if get_setting(db, "demo_mode", False) else "production"
