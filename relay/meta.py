"""Instagram private-API adapter (instagrapi).

Business login and publishing are handled separately by relay.graph.

- Connect accounts with an Instagram username + password; the instagrapi
  session state (device, uuids, cookies) is Fernet-encrypted and stored in
  the connections table alongside the password.
- instagrapi reuses its saved session on each call; if Instagram rotates the
  session during login the refreshed settings are encrypted and written back.
- Posting and commenting act as the logged-in account. No public media URL,
  no signed-JPEG gateway, no OAuth redirect. Comment-by-link works on public
  posts.

Instagram's private API is used against the Instagram Terms of Service; the
private API can rate-limit or block accounts. Keep automated volume low,
persist the saved device/session per account (RELAY does), and expect to
re-authenticate when Instagram asks for a challenge or a new device check.
"""
import json
import logging
import os
import re

from .db import db, stamp

SCOPE = "instagram_content_publish"
LOGIN_METHOD = "instagram"  # connections created by tokens.connect_password (username + password)
BROWSER_LOGIN_METHOD = "browser"  # connections created by a manual sign-in in RELAY's browser (relay.igbrowser)
LEGACY_MESSAGE = ("This account was connected with the old Meta login, which RELAY no longer uses. "
                  "Reconnect it under Integrations → Instagram (sign in with the browser, or use the username and password).")

LOG = logging.getLogger("relay.meta")


class ProviderError(Exception):
    """Instagram rejected the request, or the outcome is unknown.

    uncertain=True means the request was sent and the outcome is not
    confirmable from the response; such items are quarantined and never
    auto-retried.
    """
    def __init__(self, message, transient=False, uncertain=False, diagnostics=None):
        super().__init__(message)
        self.transient = transient
        self.uncertain = uncertain
        self.diagnostics = diagnostics or {}


def cipher():
    from cryptography.fernet import Fernet
    try:
        return Fernet(os.environ["META_TOKEN_KEY"].encode())
    except KeyError:
        raise ProviderError("Set META_TOKEN_KEY (a Fernet key) in the server environment first.") from None
    except Exception:
        raise ProviderError("META_TOKEN_KEY is not a valid Fernet key.") from None


def configured():
    """Enough configuration to store credentials: a valid Fernet key and instagrapi."""
    try:
        cipher()
        import instagrapi  # noqa: F401
    except Exception:
        return False
    return True


def publishing_configured():
    return configured()


def legacy(connection):
    """A connection whose token is an old Meta OAuth token, not an Instagram password."""
    return bool(connection) and connection.get("login_method") not in (LOGIN_METHOD, BROWSER_LOGIN_METHOD)


def browser(connection):
    """A connection that acts through a manually signed-in browser profile (relay.igbrowser)."""
    return bool(connection) and connection.get("login_method") == BROWSER_LOGIN_METHOD


def _ops():
    from .igbrowser import ops
    return ops


def credential(connection):
    """Decrypt the stored Instagram password for a connection."""
    if legacy(connection):
        # Sending an OAuth token to Instagram as a password fails and, repeated, can lock the account.
        raise ProviderError(LEGACY_MESSAGE)
    return cipher().decrypt(connection["token"]).decode()


def _stored_settings(connection):
    blob = connection.get("session")
    if not blob:
        return None
    try:
        return json.loads(cipher().decrypt(blob).decode())
    except Exception:
        return None


def _persist_settings(account_id, settings):
    if not settings:
        return
    try:
        payload = cipher().encrypt(json.dumps(settings).encode())
    except Exception:
        LOG.warning("Could not encrypt instagrapi session for account %s", account_id)
        return
    with db(True) as c:
        c.execute("UPDATE connections SET session=?,refresh_after=NULL,refreshed=?,refresh_error=NULL WHERE account_id=?",
                  (payload, stamp(), account_id))


_RELOGIN = ("ClientLoginRequired", "BadPassword", "BadCredentials", "LoginRequired", "ReloginAttemptExceeded")
_TRANSIENT = ("ClientThrottledError", "PleaseWaitFewMinutes", "RateLimitError", "ClientConnectionError",
              "ClientRequestTimeout", "ClientIncompleteReadError", "ClientGraphqlError")
_CHALLENGE = ("ChallengeRequired", "TwoFactorRequired", "CheckpointRequired", "ChallengeRedirection")


def _translate(exc, uncertain=False):
    name = exc.__class__.__name__
    if name in _CHALLENGE:
        return ProviderError(f"Instagram asked this account for a security check ({name}). "
                             "Resolve the check in the Instagram app on the account's device, then reconnect in RELAY.",
                             uncertain=uncertain)
    if name in _RELOGIN:
        return ProviderError(f"Instagram rejected the login for this account ({name}). Reconnect the account with its current password.",
                             uncertain=uncertain)
    if name == "FeedbackRequired":
        return ProviderError("Instagram refused the action (feedback_required). Stop Instagram activity on this account for a while before trying again.",
                             transient=True, uncertain=uncertain)
    if name == "CommentsDisabled":
        return ProviderError("Comments are disabled on that post.", uncertain=uncertain)
    if name == "MediaNotFound":
        return ProviderError("That post was not found. It may be private, deleted, or the URL is wrong.", uncertain=uncertain)
    if name in _TRANSIENT:
        return ProviderError(f"Instagram is temporarily unavailable for this account ({name or 'rate limited'}). Try again later.",
                             transient=True, uncertain=uncertain)
    detail = str(exc).strip() if isinstance(exc, Exception) else ""
    return ProviderError(f"Instagram request failed ({name}). {detail}".strip(),
                         transient=name.startswith(("ClientConnection", "ClientRequest")),
                         uncertain=uncertain)


def client(account, connection):
    """An authenticated instagrapi client for the account, with session reuse."""
    from instagrapi import Client
    if legacy(connection):
        raise ProviderError(LEGACY_MESSAGE)
    cl = Client()
    stored = _stored_settings(connection)
    if stored:
        try:
            cl.set_settings(stored)
        except Exception:
            LOG.warning("Stored instagrapi session for account %s is not reusable; falling back to password.", account["id"])
    try:
        cl.login(account["handle"], credential(connection))
    except Exception as exc:
        raise _translate(exc) from None
    try:
        if cl.get_settings() != stored:
            _persist_settings(account["id"], cl.get_settings())
    except Exception:
        pass
    return cl


def user_id(cl):
    pk = getattr(cl, "user_id", None)
    if not pk:
        raise ProviderError("Instagram did not return the account's user id.")
    return str(pk)


def connect(username, password, verification_code=""):
    """Verify a username/password and return (identity, encrypted_password, encrypted_session)."""
    from instagrapi import Client
    username = (username or "").strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9._]{1,30}", username):
        raise ProviderError("Enter a valid Instagram username.")
    if not isinstance(password, str) or not password:
        raise ProviderError("Enter the account's Instagram password.")
    cl = Client()
    try:
        cl.login(username, password, verification_code=(verification_code or "").strip() or "")
    except Exception as exc:
        if exc.__class__.__name__ in ("TwoFactorRequired",) and not verification_code:
            raise ProviderError("Instagram requires a two-factor code. Enter the 6-digit code from the account's authenticator app.") from None
        raise _translate(exc) from None
    pk = user_id(cl)
    followers = None
    try:
        info = cl.user_info(int(pk) if pk.isdigit() else pk)
        followers = getattr(info, "follower_count", None)
    except Exception as exc:
        LOG.warning("Could not read profile for @%s: %s", username, exc)
    return ({"user_id": str(pk), "username": username, "followers_count": followers},
            cipher().encrypt(password.encode()),
            cipher().encrypt(json.dumps(cl.get_settings()).encode()))


def account_profile(account, connection):
    if connection and connection.get("login_method")=="unified" and os.getenv("RELAY_META_OAUTH")=="1":
        from . import graph
        return graph.account_profile(account,connection)
    if browser(connection):
        return _ops().account_profile(account, connection)
    cl = client(account, connection)
    pk = int(user_id(cl)) if user_id(cl).isdigit() else user_id(cl)
    followers = None
    try:
        followers = getattr(cl.user_info(pk), "follower_count", None)
    except Exception:
        pass
    return {"user_id": user_id(cl), "username": account["handle"], "followers_count": followers}


def check_connection(account, connection):
    if connection and connection.get("login_method")=="unified" and os.getenv("RELAY_META_OAUTH")=="1":
        from . import graph
        return graph.account_profile(account,connection)
    if browser(connection):
        return _ops().check_connection(account, connection)
    cl = client(account, connection)
    return {"username": account["handle"], "user_id": user_id(cl)}


# ------------------------------------------------------------------- media

def _full_id(media):
    full = getattr(media, "id", None)
    if full:
        return str(full)
    return str(getattr(media, "pk", ""))


def _pk(media_id):
    pk = str(media_id).split("_", 1)[0]
    return int(pk) if pk.isdigit() else pk


def list_media(account, connection, limit=12):
    if browser(connection):
        return _ops().list_media(account, connection, limit)
    cl = client(account, connection)
    pk = account.get("external_id") or user_id(cl)
    pk = int(pk) if str(pk).isdigit() else pk
    try:
        medias = cl.user_medias(pk, amount=limit)
    except Exception as exc:
        raise _translate(exc) from None
    items = []
    for m in medias:
        items.append({
            "id": _full_id(m),
            "caption": (getattr(m, "caption_text", "") or "")[:2200],
            "permalink": f"https://www.instagram.com/p/{getattr(m, 'code', '')}/" if getattr(m, "code", None) else None,
            "timestamp": str(getattr(m, "taken_at", "") or ""),
            "media_type": getattr(m, "media_type", None),
            "comments_count": getattr(m, "comment_count", None),
        })
    return items


def create_media(account, connection, path, caption, *, alt_text="", ai_generated=False):
    if browser(connection):
        return _ops().create_media(account, connection, path, caption, alt_text=alt_text, ai_generated=ai_generated)
    if str(path).lower().endswith(".mp4"):
        raise ProviderError("Video publishing needs an account connected with browser sign-in.")
    cl = client(account, connection)
    extra_data = {}
    if alt_text:
        extra_data["custom_accessibility_caption"] = alt_text
    if ai_generated:
        extra_data["text_post_app_badge"] = 1  # best effort; Instagram decides the label
    try:
        media = cl.photo_upload(path, caption, extra_data=extra_data or None)
    except Exception as exc:
        raise _translate(exc, uncertain=True) from None
    full = _full_id(media)
    if not full:
        raise ProviderError("Instagram did not confirm the published post.", uncertain=True)
    return full


def verify(media_id, account, connection):
    if connection and connection.get("login_method")=="unified" and os.getenv("RELAY_META_OAUTH")=="1":
        from . import graph
        return graph.verify_post(media_id,connection)
    if browser(connection):
        return _ops().verify(media_id, account, connection)
    cl = client(account, connection)
    try:
        info = cl.media_info(_pk(media_id))
    except Exception as exc:
        raise _translate(exc, uncertain=True) from None
    code = getattr(info, "code", None)
    return {"permalink": f"https://www.instagram.com/p/{code}/" if code else None}


def media_info_by_url(account, connection, url):
    """Resolve any public p/reel URL to (full media id, url, caption, owner handle)."""
    if browser(connection):
        return _ops().media_info_by_url(account, connection, url)
    cl = client(account, connection)
    try:
        pk = cl.media_pk_from_url(url)
        info = cl.media_info(int(pk) if str(pk).isdigit() else pk)
    except Exception as exc:
        raise _translate(exc) from None
    full = _full_id(info)
    user = getattr(info, "user", None)
    return full, url, getattr(info, "caption_text", "") or "", (getattr(user, "username", "") or "")


# ----------------------------------------------------------------- comments

def list_comments(media_id, connection, limit=50, account=None):
    if browser(connection):
        return _ops().list_comments(media_id, connection, limit, account)
    if account is None:
        raise ProviderError("list_comments requires the account.")
    cl = client(account, connection)
    try:
        comments = cl.media_comments(media_id, amount=limit)
    except Exception as exc:
        raise _translate(exc) from None
    items = []
    for c in comments:
        user = getattr(c, "user", None)
        replies = []
        try:
            for reply in cl.media_comment_replies(media_id, getattr(c, "pk", 0) or 0, amount=50):
                ruser = getattr(reply, "user", None)
                replies.append({"username": getattr(ruser, "username", "") or ""})
        except Exception:
            replies = []
        items.append({
            "id": str(getattr(c, "pk", "")),
            "text": getattr(c, "text", "") or "",
            "username": getattr(user, "username", "") or "",
            "replies": replies,
        })
    return items


def reply_comment(media_id, comment_id, message, connection, account=None):
    if browser(connection):
        return _ops().reply_comment(media_id, comment_id, message, connection, account)
    if account is None:
        raise ProviderError("reply_comment requires the account.")
    cl = client(account, connection)
    try:
        result = cl.media_comment(media_id, message, replied_to_comment_id=int(comment_id))
    except Exception as exc:
        raise _translate(exc, uncertain=True) from None
    pk = getattr(result, "pk", None)
    if not pk:
        raise ProviderError("Instagram did not confirm the reply.", uncertain=True)
    return str(pk)


def create_comment(media_id, message, connection, account=None):
    if browser(connection):
        return _ops().create_comment(media_id, message, connection, account)
    if account is None:
        raise ProviderError("create_comment requires the account.")
    cl = client(account, connection)
    try:
        result = cl.media_comment(media_id, message)
    except Exception as exc:
        raise _translate(exc, uncertain=True) from None
    pk = getattr(result, "pk", None)
    if not pk:
        raise ProviderError("Instagram did not confirm the comment.", uncertain=True)
    return str(pk)
