import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("RELAY_DATA", ROOT / "data"))
MEDIA = DATA / "media"

def uid(prefix):
    return f"{prefix}-{uuid4().hex[:12]}"

def now(offset=0):
    return datetime.now(timezone.utc).replace(microsecond=0) + timedelta(seconds=offset)

def stamp(offset=0):
    return now(offset).isoformat()

def worker_online(heartbeat):
    return bool(heartbeat and heartbeat >= stamp(-30))

def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

def load(value):
    return json.loads(value)

@contextmanager
def db(write=False):
    DATA.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATA / "relay.sqlite", timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=15000")
    try:
        if write:
            connection.execute("BEGIN IMMEDIATE")
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()

def rows(c, sql, args=()):
    return [dict(row) for row in c.execute(sql, args)]

def one(c, sql, args=()):
    return next(iter(rows(c, sql, args)), None)

def set_setting(c, key, value):
    c.execute("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))

def setting(c, key, default=""):
    row = one(c, "SELECT value FROM settings WHERE key=?", (key,))
    return row["value"] if row else default

def emit(c, kind, message, campaign=None, job=None, severity="info"):
    c.execute("INSERT INTO events(campaign_id,job_id,kind,severity,message,created) VALUES (?,?,?,?,?,?)",
              (campaign, job, kind, severity, message, stamp()))

def migrate():
    with db(True) as c:
        version = c.execute("PRAGMA user_version").fetchone()[0]
        for number in range(version+1,14):
            migration=Path(__file__).parent / "migrations" / f"{number:03}.sql"
            for statement in migration.read_text().split(";"):
                if statement.strip():
                    c.execute(statement)
            c.execute(f"PRAGMA user_version={number}")
        # Preserve compatibility with pre-migration databases.
        columns=[row[1] for row in c.execute("PRAGMA table_info(connections)")]
        if "session" not in columns:
            c.execute("ALTER TABLE connections ADD COLUMN session BLOB")
    MEDIA.mkdir(parents=True, exist_ok=True)
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
