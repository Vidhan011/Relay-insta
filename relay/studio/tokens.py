"""Instagram credentials: connect an account with username and password.

instagrapi authenticates with the account's Instagram password. RELAY keeps
the password and the full instagrapi session state Fernet-encrypted in the
connections table. instagrapi refreshes the session transparently on each
login when Instagram rotates it; RELAY persists the new settings automatically
(see relay.meta.client). No manual token renewal, no 60-day expiry.
"""
import json
import logging
import re

from .. import meta
from ..db import db, dump, emit, one, rows, stamp, uid
from ..workflow import Rejected

LOG = logging.getLogger("relay.tokens")


def connect_password(username, password, verification_code=""):
    """Verify a username/password and store it encrypted. Returns the account id."""
    username = re.sub(r"^@+", "", (username or "").strip())
    if not re.fullmatch(r"[A-Za-z0-9._]{1,30}", username):
        raise Rejected("Enter a valid Instagram username.", 400)
    if not isinstance(password, str) or not password.strip():
        raise Rejected("Enter the account's Instagram password.", 400)
    if not meta.configured():
        raise Rejected("Set META_TOKEN_KEY (a Fernet key) in the server environment first.")
    try:
        identity, enc_password, enc_session = meta.connect(username, password, verification_code)
    except meta.ProviderError as error:
        raise Rejected(str(error)) from None
    return _store(identity, enc_password, meta.LOGIN_METHOD, enc_session)


def connect_browser(identity):
    """Store an account signed in through the browser (relay.igbrowser.signin). Returns the account id."""
    token = meta.cipher().encrypt(json.dumps({"profile": str(identity["user_id"])}).encode())
    return _store(identity, token, meta.BROWSER_LOGIN_METHOD, None)


def _store(identity, token, login_method, enc_session):
    external = identity["user_id"]
    handle = identity["username"]
    with db(True) as c:
        existing = one(c, "SELECT id FROM accounts WHERE environment='live' AND external_id=?", (external,)) \
            or one(c, "SELECT id FROM accounts WHERE environment='live' AND handle=? COLLATE NOCASE", (handle,))
        aid = existing["id"] if existing else uid("ig")
        followers = identity.get("followers_count") if type(identity.get("followers_count")) is int else None
        c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,kind,external_id)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                     handle=excluded.handle,status='Ready',external_id=excluded.external_id,followers=COALESCE(?,accounts.followers)""",
                  (aid, "live", handle, handle, "Unspecified", "Professional", "Unspecified", followers or 0, 0, 0, "Ready",
                   "Professional", external, followers))
        c.execute("""INSERT INTO connections(account_id,token,scopes,expires,login_method,refresh_after,refreshed,refresh_error)
                     VALUES (?,?,?,?,?,NULL,?,NULL) ON CONFLICT(account_id) DO UPDATE SET
                     token=excluded.token,expires=excluded.expires,login_method=excluded.login_method,
                     refresh_after=NULL,refreshed=excluded.refreshed,refresh_error=NULL""",
                  (aid, token, dump([meta.SCOPE]), "9999-12-31T23:59:59+00:00", login_method, stamp()))
        c.execute("UPDATE connections SET session=? WHERE account_id=?", (enc_session, aid))
        c.execute("UPDATE voice_profiles SET account_id=?,updated=? WHERE handle=? COLLATE NOCASE AND account_id IS NULL",
                  (aid, stamp(), handle))
        how = "through the browser" if login_method == meta.BROWSER_LOGIN_METHOD else "with a password"
        emit(c, "integration", f"Instagram account connected {how} · @{handle}")
    return aid


def refresh_one(account_id):
    """Re-authenticate a stored account to verify credentials and roll the session forward."""
    with db() as c:
        account = one(c, "SELECT * FROM accounts WHERE id=?", (account_id,))
        conn = one(c, "SELECT * FROM connections WHERE account_id=?", (account_id,))
    if not conn:
        raise Rejected("Connect the account first.")
    try:
        profile = meta.check_connection(account, conn)
    except meta.ProviderError as error:
        with db(True) as c:
            c.execute("UPDATE connections SET refresh_error=? WHERE account_id=?",
                      (str(error)[:300], account_id))
            emit(c, "integration", f"Session check failed · @{account['handle']}: {error}", severity="warning")
        raise Rejected(str(error)) from None
    with db(True) as c:
        c.execute("UPDATE connections SET refreshed=?,refresh_error=NULL WHERE account_id=?", (stamp(), account_id))
        emit(c, "integration", f"Connection verified · @{profile['username']}")
    return stamp()


def refresh_due():
    """No periodic renewal exists: instagrapi logins refresh the session transparently."""
    return 0
