"""Cloud inventory and explicit verification. Discovery never starts a browser."""
import hashlib
import os

import httpx

from . import activity, meta
from .browser_runtime import endpoint
from .db import db, dump, emit, load, one, rows, set_setting, setting, stamp, uid
from .igbrowser import ops, profile
from .workflow import Rejected


def inventory():
    token = os.getenv("BROWSERLESS_TOKEN", "").strip()
    if not token:
        raise meta.ProviderError("Set BROWSERLESS_TOKEN and restart Relay.")
    url = endpoint().replace("wss://", "https://") + "/profiles"
    found = {}
    try:
        with httpx.Client(timeout=15) as client:
            while True:
                response = client.get(url, params={"token": token, "limit": 100, "offset": len(found)})
                response.raise_for_status()
                page = response.json()
                if not isinstance(page, list):
                    raise ValueError
                for item in page:
                    key, name = item["id"], item["name"]
                    if not all(isinstance(x, str) and x.strip() for x in (key, name)) or key in found:
                        raise ValueError
                    found[key] = {"id": key, "name": name, "cookies": int(item["cookieCount"])}
                if len(page) < 100:
                    return found
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            raise meta.BrowserCapacity() from None
        raise meta.ProviderError(f"Browserless returned HTTP {exc.response.status_code}. Check token and quota.") from None
    except (httpx.HTTPError, TypeError, ValueError, KeyError):
        raise meta.ProviderError("Cannot read Browserless profiles. Check connectivity and endpoint.") from None


def review(c, key, reason):
    c.execute("UPDATE connections SET refresh_error=? WHERE cloud_id=?", (reason, key))
    c.execute("""UPDATE accounts SET status='Review' WHERE status='Ready'
                 AND id IN (SELECT account_id FROM connections WHERE cloud_id=?)""", (key,))


def sync():
    profiles = inventory()
    with db(True) as c:
        for row in rows(c, "SELECT cloud_id,cloud_name FROM connections WHERE cloud_id IS NOT NULL"):
            key = row["cloud_id"]
            if profiles.get(key, {}).get("name") != row["cloud_name"]:
                review(c, key, "Profile missing or renamed. Verify the current profile in Accounts.")
        snapshot = {"profiles": list(profiles.values()), "synced_at": stamp()}
        set_setting(c, "browserless_inventory", dump(snapshot))
    return snapshot


def connect_browser(identity, key, name):
    external = str(identity["user_id"])
    handle = identity["username"]
    encrypted = meta.cipher().encrypt(dump({"profile": external}).encode())
    with db(True) as c:
        owner = one(c, """SELECT a.external_id FROM connections k JOIN accounts a ON a.id=k.account_id
                          WHERE k.cloud_id=? OR (k.cloud_name=? AND k.cloud_id<>?)""", (key, name, key))
        if owner and owner["external_id"] != external:
            raise Rejected("This profile is linked to another Instagram identity. Review the mapping first.")
        existing = one(c, """SELECT a.id,a.status,k.cloud_id FROM accounts a LEFT JOIN connections k ON k.account_id=a.id
                             WHERE a.environment='live' AND a.external_id=?""", (external,))
        if existing and (existing["status"] == "Archived" or existing["cloud_id"] not in (None, key)):
            raise Rejected("Account archived or already linked. Review the existing account first.")
        aid = existing["id"] if existing else uid("ig")
        if one(c, """SELECT id FROM accounts WHERE environment='live' AND handle=? COLLATE NOCASE
                     AND id<>?""", (handle, aid)):
            raise Rejected("This handle belongs to another saved account.")
        followers = identity.get("followers_count")
        c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,kind,external_id)
                     VALUES (?,'live',?,?,'Unspecified','Unspecified','Unspecified',?,0,0,'Ready','Instagram',?)
                     ON CONFLICT(id) DO UPDATE SET handle=excluded.handle,name=excluded.name,status='Ready',
                     followers=coalesce(?,accounts.followers)""", (aid,handle,handle,followers or 0,external,followers))
        c.execute("DELETE FROM connections WHERE account_id=?", (aid,))
        c.execute("""INSERT INTO connections(account_id,token,scopes,expires,login_method,refreshed,cloud_id,cloud_name)
                     VALUES (?,?,'[]','9999-12-31T23:59:59+00:00','browserless',?,?,?)""",
                  (aid, encrypted, stamp(), key, name))
        c.execute("UPDATE voice_profiles SET account_id=?,updated=? WHERE handle=? COLLATE NOCASE AND account_id IS NULL",
                  (aid, stamp(), handle))
        emit(c, "integration", f"Verified Browserless profile for @{handle}")
    return aid


def verify(key):
    item = inventory().get(key) if isinstance(key, str) else None
    if not item:
        raise Rejected("Profile unavailable. Sync profiles again.", 404)
    meta.cipher()
    with db() as c:
        previous = one(c, """SELECT external_id FROM accounts JOIN connections ON account_id=id
                             WHERE cloud_id=?""", (key,))
    expected = previous["external_id"] if previous else None
    lock = expected or hashlib.sha256(key.encode()).hexdigest()
    try:
        with profile.session(lock, expected, profile_name=item["name"]) as (ctx, page):
            user = profile.ensure_signed_in(ctx, page, expected)
            if not user.isdigit():
                raise meta.ProviderError(profile.REAUTH)
            identity = ops.identify(page, user)
            profile.ensure_signed_in(ctx, page, user)
        aid = connect_browser(identity, key, item["name"])
        return {"account_id": aid, "handle": identity["username"]}
    except meta.BrowserCapacity:
        # Provider limits say nothing about the Instagram login.
        raise
    except (meta.ProviderError, Rejected) as exc:
        message = str(exc)
    except Exception:
        message = "Browser verification failed. Check the saved login and try again."
    with db(True) as c:
        review(c, key, message)
    raise Rejected(message)


def register(app, api, body):
    @app.get(api + "/browserless/activity")
    def browser_activity():
        return {"active": activity.current()}

    @app.get(api + "/browserless/profiles")
    def saved_profiles():
        with db() as c:
            return load(setting(c, "browserless_inventory", '{"profiles":null}'))

    @app.post(api + "/browserless/sync")
    def sync_profiles():
        with activity.interactive("inventory", "Syncing Browserless profiles"):
            return sync()

    @app.post(api + "/browserless/verify")
    def verify_profile():
        key = body().get("id")
        with db() as c:
            saved = load(setting(c, "browserless_inventory", '{"profiles":[]}'))
            name = next((p["name"] for p in saved["profiles"] if p["id"] == key), "profile")
        with activity.interactive("verify", f"Verifying {name}"):
            return verify(key)


if __name__ == "__main__":
    from dotenv import load_dotenv
    from .db import ROOT

    load_dotenv(ROOT / ".env")
    try:
        profiles = inventory()
    except meta.ProviderError as error:
        raise SystemExit(str(error)) from None
    print(f"Saved Browserless profiles: {len(profiles)}")
    for item in profiles.values():
        print(f"{item['name']!r} ({item['cookies']} cookies)")
