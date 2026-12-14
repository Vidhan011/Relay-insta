"""Policy gate for the supervised browser agent.

Hard rules, enforced in code:
- Only the handle pinned in the config is ever actioned on.
- Daily action cap; actions are counted from the audit log timestamps.
- Dry-run is the default; live requires RELAY_BROWSER_AGENT_LIVE=1.
- Kill switch: presence of data/browser_agent/KILL stops all actions.
- Challenges / unexpected UI abort the run; they are never handled by the agent.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

DATA_DIR = Path(os.environ.get("RELAY_DATA", Path(__file__).resolve().parents[2] / "data")) / "browser_agent"
STATE_FILE = DATA_DIR / "state.json"
KILL_FILE = DATA_DIR / "KILL"
AUDIT_FILE = DATA_DIR / "audit.jsonl"

DEFAULT_CONFIG = {
    "handle": "",            # must be set to YOUR account handle, without @
    "daily_cap": 5,
    "allowed_actions": ["comment"],
    "profile_dir": str(DATA_DIR / "profile"),
}


class PolicyViolation(Exception):
    """A policy rule stopped the action before it reached the browser."""


def kill_switch_active() -> bool:
    return KILL_FILE.exists()


def load_state() -> dict:
    if not STATE_FILE.exists():
        return dict(DEFAULT_CONFIG)
    with STATE_FILE.open() as f:
        state = json.load(f)
    merged = dict(DEFAULT_CONFIG)
    merged.update(state)
    return merged


def save_state(state: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    with tmp.open("w") as f:
        json.dump(state, f, indent=2, sort_keys=True)
    tmp.replace(STATE_FILE)


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def actions_today() -> int:
    if not AUDIT_FILE.exists():
        return 0
    today = _today()
    count = 0
    with AUDIT_FILE.open() as f:
        for line in f:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if entry.get("ts", "").startswith(today) and entry.get("result") == "ok" and not entry.get("dry_run"):
                count += 1
    return count


def check_can_act(action: str) -> dict:
    """Raise PolicyViolation unless an action is allowed right now. Returns state."""
    if kill_switch_active():
        raise PolicyViolation(f"Kill switch present at {KILL_FILE}. Delete it deliberately to resume.")
    state = load_state()
    handle = (state.get("handle") or "").lstrip("@").strip()
    if not handle:
        raise PolicyViolation("No handle configured. Set 'handle' in data/browser_agent/state.json to YOUR account.")
    if action not in state.get("allowed_actions", []):
        raise PolicyViolation(f"Action '{action}' is not in allowed_actions.")
    cap = int(state.get("daily_cap", 5))
    used = actions_today()
    if used >= cap:
        raise PolicyViolation(f"Daily cap reached ({used}/{cap} live actions today).")
    return state


def record_action(entry: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    entry = dict(entry)
    entry.setdefault("ts", datetime.now(timezone.utc).isoformat())
    with AUDIT_FILE.open("a") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")
