"""Append-only audit log for the browser agent. Identity, not secrets."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

DATA_DIR = Path(os.environ.get("RELAY_DATA", Path(__file__).resolve().parents[2] / "data")) / "browser_agent"
AUDIT_FILE = DATA_DIR / "audit.jsonl"


def append_audit(handle: str, action: str, detail: str, *, result: str, dry_run: bool, url: str = "") -> dict:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "handle": handle.lstrip("@"),
        "action": action,
        "detail": detail[:500],
        "result": result,
        "dry_run": bool(dry_run),
        "url": url[:500],
    }
    with AUDIT_FILE.open("a") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")
    return entry
