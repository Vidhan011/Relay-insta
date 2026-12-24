"""Per-account Chromium profiles, the profile lock, and in-page Instagram reads."""
import contextlib
import fcntl
import json
import os
import re
import time
from pathlib import Path

from .. import db as store
from ..meta import ProviderError

HOME = "https://www.instagram.com/"
LOGIN_URL = "https://www.instagram.com/accounts/login/"
WEB_APP_ID = "936619743392459"  # the public app id the instagram.com web client sends
VIEWPORT = {"width": 1280, "height": 800}
REAUTH = ("Instagram signed this account out or asked for a security check. "
          "Sign in again under Integrations → Instagram → Sign in with browser.")
_KEY = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def root():
    path = Path(os.getenv("RELAY_BROWSER_PROFILES", store.DATA / "browser_profiles"))
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def profile_dir(key):
    if not _KEY.match(str(key)):
        raise ProviderError("Invalid browser profile id.")
    return root() / str(key)


def headless():
    return os.getenv("RELAY_BROWSER_HEADLESS") == "1"


@contextlib.contextmanager
def locked(key, timeout=180):
    """One browser per profile at a time (Chromium refuses to share a profile)."""
    lock_path = root() / f"{key}.lock"
    with open(lock_path, "w") as handle:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise ProviderError("This account's browser is busy with another action. Try again shortly.",
                                        transient=True) from None
                time.sleep(0.5)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def launch(pw, path, *, show=None):
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    extra = {}
    if show and os.getenv("RELAY_EMBEDDED_DISPLAY")=="1" and os.getenv("RELAY_DATA","").startswith("/tmp/relay-display-"):
        extra.update(args=["--kiosk","--window-size=1366,960","--disable-sync"],accept_downloads=False)
    record = os.getenv("RELAY_BROWSER_RECORD_DIR")
    if record:  # opt-in screen recording of the automation browser, e.g. for demos
        Path(record).mkdir(parents=True, exist_ok=True)
        extra = {"record_video_dir": record, "record_video_size": VIEWPORT}
    return pw.chromium.launch_persistent_context(
        str(path), headless=headless() if show is None else not show,
        viewport=VIEWPORT, device_scale_factor=1, locale="en-US", **extra)


@contextlib.contextmanager
def session(key, expected_user_id=None):
    """A signed-in page for the profile: yields (context, page)."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise ProviderError("Playwright is not installed. Run: .venv/bin/pip install playwright && "
                            ".venv/bin/python -m playwright install chromium") from None
    path = profile_dir(key)
    if not path.is_dir():
        raise ProviderError(REAUTH)
    with locked(key), sync_playwright() as pw:
        ctx = launch(pw, path)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(HOME, wait_until="domcontentloaded", timeout=45_000)
            ensure_signed_in(ctx, page, expected_user_id)
            yield ctx, page
        finally:
            with contextlib.suppress(Exception):
                ctx.close()


def cookies(ctx):
    return {c["name"]: c["value"] for c in ctx.cookies(HOME)}


def signed_in_user(ctx):
    jar = cookies(ctx)
    if jar.get("sessionid") and jar.get("ds_user_id"):
        return jar["ds_user_id"]
    return None


def on_security_page(url):
    path = re.sub(r"^https?://[^/]+", "", url or "")
    return path.startswith(("/accounts/login", "/challenge", "/accounts/suspended", "/accounts/disabled",
                            "/auth_platform", "/two_factor"))


def ensure_signed_in(ctx, page, expected_user_id=None):
    user = signed_in_user(ctx)
    if not user or on_security_page(page.url):
        raise ProviderError(REAUTH)
    if expected_user_id and str(expected_user_id) != str(user):
        raise ProviderError("The saved browser profile is signed in to a different Instagram account. "
                            "Sign in again with the right account.")
    return user


_FETCH = """async ([path, appId]) => {
  const r = await fetch(path, {credentials: 'include', headers: {
    'X-IG-App-ID': appId, 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'}});
  return {status: r.status, url: r.url, body: await r.text()};
}"""


def api(page, path):
    """GET an instagram.com JSON endpoint as the signed-in web client."""
    if not path.startswith("/api/"):
        raise ValueError("Only instagram.com /api/ paths are read.")
    if not (page.url or "").startswith(HOME):
        page.goto(HOME, wait_until="domcontentloaded", timeout=45_000)
    try:
        result = page.evaluate(_FETCH, [path, WEB_APP_ID])
    except Exception as error:  # e.g. the page navigated mid-request
        if error.__class__.__name__ == "TargetClosedError":
            raise
        raise ProviderError(f"The Instagram page was busy ({str(error).splitlines()[0][:120]}). Try again.",
                            transient=True) from None
    status, text = result["status"], result["body"] or ""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = None
    message = (data or {}).get("message", "") if isinstance(data, dict) else ""
    if status in (401, 403) or on_security_page(result.get("url")) or message in ("login_required", "checkpoint_required",
                                                                                   "challenge_required"):
        raise ProviderError(REAUTH)
    if status == 429 or message == "Please wait a few minutes before you try again.":
        raise ProviderError("Instagram is rate limiting this account. Try again later.", transient=True)
    if status == 404:
        raise ProviderError("That post was not found. It may be private, deleted, or the URL is wrong.")
    if status >= 400 or not isinstance(data, dict):
        raise ProviderError(f"Instagram returned an unexpected response (HTTP {status}).", transient=status >= 500)
    return data


_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def shortcode_to_pk(code):
    pk = 0
    for ch in code:
        pk = pk * 64 + _ALPHABET.index(ch)
    return str(pk)


def shortcode_from_url(url):
    match = re.match(r"^https?://(?:www\.)?instagram\.com/(?:[A-Za-z0-9._]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)", url or "")
    if not match:
        raise ProviderError("Enter an instagram.com post or reel link.")
    return match.group(1)


def media_pk(media_id):
    pk = str(media_id).split("_", 1)[0]
    if not pk.isdigit():
        raise ProviderError("Invalid Instagram media id.")
    return pk
