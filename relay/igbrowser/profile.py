"""Cloud browser sessions, the profile lock, and in-page Instagram reads."""
import contextlib
import fcntl
import re
import time

from ..browser_runtime import DEFAULT_VIEWPORT, persistent_context
from .. import db as store
from ..meta import ProviderError

HOME = "https://www.instagram.com/"
REAUTH = ("Instagram signed this account out or asked for a security check. "
          "Refresh the login in Browserless, then verify it in Accounts.")


def root():
    path = store.DATA / "account_locks"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


@contextlib.contextmanager
def locked(key, timeout=180):
    """Serialize actions across the worker and dashboard."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", str(key)):
        raise ProviderError("Invalid account lock.")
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


@contextlib.contextmanager
def session(key, expected_user_id=None, *, profile_name):
    with locked(key), persistent_context(profile_name) as ctx:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        # A saved profile ignores the launch viewport and opens at its own size. Claude's
        # click coordinates and Instagram's sidebar layout both depend on this one.
        page.set_viewport_size(DEFAULT_VIEWPORT)
        response = page.goto(HOME, wait_until="domcontentloaded", timeout=45_000)
        if not page.url.startswith(HOME) or (response and response.status >= 400):
            raise ProviderError("Instagram is unavailable. Check the session in Browserless.", transient=True)
        ensure_signed_in(ctx, page, expected_user_id)
        yield ctx, page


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
