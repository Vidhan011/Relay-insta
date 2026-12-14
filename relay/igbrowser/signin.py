"""Manual browser sign-in, run as its own process by the RELAY server.

    python -m relay.igbrowser.signin <token>

Opens a visible Chromium window on Instagram's login page with a fresh
profile. The person signs in themselves (2FA and security checks included).
RELAY only watches the cookie jar for the session cookie, then confirms the
account through Instagram's own profile endpoint, files the profile under the
account's Instagram user id, and stores the connection. The password never
passes through RELAY.
"""
import contextlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import traceback

from ..meta import ProviderError
from .profile import LOGIN_URL, launch, locked, on_security_page, profile_dir, root, signed_in_user

TIMEOUT = 15 * 60
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{8,40}$")


def _status_path(token):
    if not _TOKEN.match(token or ""):
        raise ValueError("bad sign-in token")
    folder = root() / "signins"
    folder.mkdir(exist_ok=True, mode=0o700)
    return folder / f"{token}.json"


def write_status(token, **status):
    status["updated"] = time.time()
    path = _status_path(token)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(status))
    tmp.replace(path)


def read_status(token):
    try:
        path = _status_path(token)
    except ValueError:
        return None
    if not path.exists():
        return None
    status = json.loads(path.read_text())
    pid = status.get("pid")
    if status.get("state") == "waiting" and pid and not _alive(pid):
        status = {**status, "state": "failed", "error": "The sign-in window stopped unexpectedly."}
    return status


def _alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    with contextlib.suppress(Exception):
        with open(f"/proc/{pid}/stat") as f:
            if f.read().split()[2] == "Z":
                return False
    return True


def start():
    """Launch the sign-in window in a child process; returns the token to poll."""
    token = secrets.token_urlsafe(12)
    write_status(token, state="starting")
    with open(_status_path(token).with_suffix(".log"), "w") as log:
        proc = subprocess.Popen([sys.executable, "-m", "relay.igbrowser.signin", token], stdout=log, stderr=log,
                                stdin=subprocess.DEVNULL, start_new_session=True, env=os.environ.copy())
    write_status(token, state="waiting", pid=proc.pid)
    return token


def log(message):
    print(time.strftime("%H:%M:%S"), message, flush=True)


def _identify(page, user_id):
    from .ops import identify
    return identify(page, user_id, log=log)


def _watch(ctx, page, token):
    """Wait for the person to sign in. Returns (user_id, identity or None, last error)."""
    deadline = time.monotonic() + TIMEOUT
    user_id, identity, last = None, None, None
    while time.monotonic() < deadline:
        try:
            if page.is_closed() or not ctx.pages:
                log("window closed")
                break
            seen = signed_in_user(ctx)
            if seen and not on_security_page(page.url):
                if seen != user_id:
                    log(f"session cookie present for user id {seen}; url {page.url}")
                    write_status(token, state="waiting", pid=os.getpid(), signed_in=True)
                user_id = seen
                try:
                    identity = _identify(page, user_id)
                    return user_id, identity, None
                except ProviderError as error:
                    last = str(error)
                    log(f"identify failed: {error}")
        except Exception as error:  # navigation in progress, window closing
            if error.__class__.__name__ == "TargetClosedError":
                log("window closed")
                break
            last = f"{error.__class__.__name__}: {str(error).splitlines()[0][:200]}"
            log(f"poll error: {last}")
        time.sleep(2)
    else:
        log("timed out")
    return user_id, identity, last


def run(token):
    from playwright.sync_api import sync_playwright
    from ..studio import tokens
    from .profile import session

    key = f"pending-{token}"
    pending = profile_dir(key)
    write_status(token, state="waiting", pid=os.getpid())
    try:
        with locked(key, timeout=5), sync_playwright() as pw:
            ctx = launch(pw, pending, show=True)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60_000)
            user_id, identity, last = _watch(ctx, page, token)
            with contextlib.suppress(Exception):
                ctx.close()
        if not user_id:
            write_status(token, state="cancelled", error="The window closed before Instagram finished signing in.")
            return 1
        target = profile_dir(user_id)
        with locked(user_id, timeout=120):
            if target.exists():
                shutil.rmtree(target)
            pending.rename(target)
        log(f"profile saved as {target.name}")
        for attempt in range(3):  # the window was closed before the account was read: read it from the saved profile
            if identity:
                break
            try:
                with session(user_id, user_id) as (ctx, page):
                    identity = _identify(page, user_id)
            except ProviderError as error:
                last = str(error)
                log(f"identify from saved profile failed: {error}")
                time.sleep(3)
        if not identity:
            write_status(token, state="failed", error=f"Signed in, but the account could not be confirmed: {last}"[:300])
            return 1
        account_id = tokens.connect_browser(identity)
        log(f"connected @{identity['username']} as {account_id}")
        write_status(token, state="connected", handle=identity["username"], account_id=account_id)
        return 0
    except Exception as error:  # surface any failure to the polling UI
        log(traceback.format_exc())
        message = str(error) if isinstance(error, ProviderError) else f"Sign-in failed ({error.__class__.__name__})."
        write_status(token, state="failed", error=message[:300])
        return 1
    finally:
        if pending.exists():
            shutil.rmtree(pending, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(run(sys.argv[1]))
