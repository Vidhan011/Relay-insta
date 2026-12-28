"""Short-lived interactive Browserless sessions for the single-process dashboard."""
import secrets
import threading
import time
from urllib.parse import urlsplit

from flask import abort, session

from . import browser_runtime as runtime, meta
from .db import db, one
from .igbrowser import ops, profile
from .studio import tokens


def interact(stop, status, preview):
    with runtime.persistent_context(None) as ctx:
        page = ctx.pages[0]
        if preview:
            runtime.show_desktop_page(page, """<body style="background:#102033;color:white;font:24px sans-serif;padding:10%">
                <h1>Browserless connected</h1><label>Test your keyboard <input></label>
                <button onclick="this.textContent='Click received'">Test click</button></body>""")
        else:
            response = page.goto(profile.LOGIN_URL, wait_until="domcontentloaded", timeout=25000)
            if response and response.status >= 400:
                raise meta.ProviderError(f"Instagram returned HTTP {response.status}. Try again later.")
        if stop.is_set():
            return
        cdp = ctx.new_cdp_session(page)
        result = cdp.send("Browserless.liveURL", {"timeout": 90000})
        url = result.get("liveURL") or ""
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not (parsed.hostname or "").endswith(".browserless.io"):
            raise meta.ProviderError("Browserless could not create a LiveURL. Check your plan and quota.")
        deadline = time.monotonic() + 90
        status.update(state="live", url=url)
        while not stop.wait(0.5) and time.monotonic() < deadline:
            if preview:
                continue
            user = profile.signed_in_user(ctx)
            if not user or not user.isdigit() or not page.url.startswith(profile.HOME) or profile.on_security_page(page.url):
                continue
            status.update(state="confirming", url=None)
            identity = ops.identify(page, user)
            with profile.locked(user, timeout=5):
                if stop.is_set():
                    return
                with db() as conn:
                    conflict = one(conn, """SELECT a.id FROM accounts a JOIN connections k ON k.account_id=a.id
                        WHERE a.environment='live' AND (a.external_id=? OR a.handle=? COLLATE NOCASE)
                        AND (k.login_method!='browser' OR a.external_id IS NOT ?)""",
                        (user, identity["username"], user))
                if conflict:
                    raise meta.ProviderError("Account already linked. Existing connection preserved.")
                runtime.save_session(profile.profile_dir(user), ctx, user)
                tokens.connect_browser(identity)
            status.update(state="connected", handle=identity["username"])
            return
        status.update(state="ended", url=None)


def register(app, api, body):
    route = api + "/browserless"
    lock = threading.Lock()
    current = {}

    def run(stop, status, preview):
        try:
            interact(stop, status, preview)
        except meta.ProviderError as exc:
            status.update(state="failed", url=None, error=str(exc))
        except Exception:
            status.update(state="failed", url=None, error="Browserless session ended or timed out. Try again.")

    @app.post(route)
    def start_browserless():
        if not runtime.remote():
            abort(404)
        mode = body().get("mode")
        if mode not in ("preview", "signin"):
            abort(400)
        runtime.endpoint()
        if mode == "signin":
            meta.cipher()
        with lock:
            if current and current["thread"].is_alive():
                return {"error": "A browser is already open. Close it first."}, 409
            token = secrets.token_urlsafe()
            stop = threading.Event()
            status = {"state": "starting"}
            thread = threading.Thread(target=run, args=(stop, status, mode == "preview"), daemon=True)
            session["browserless"] = token
            current.update(token=token, stop=stop, status=status, thread=thread)
            thread.start()
        return {"token": token}, 202

    @app.post(route + "/status")
    def browserless_status():
        data = body()
        with lock:
            if not current or current["token"] != session.get("browserless") or current["token"] != data.get("token"):
                abort(404)
            if data.get("close"):
                current["stop"].set()
                session.pop("browserless", None)
                return {"state": "ended"}
            return current["status"].copy()
