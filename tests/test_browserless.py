import os
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import httpx

from relay import browserless, browser_runtime, db, meta
from relay.igbrowser import ops, profile
from relay.workflow import Rejected
from tests import test_studio


class ProfileTests(unittest.TestCase):
    setUp = test_studio.StudioTests.setUp
    post = test_studio.StudioTests.post
    send = test_studio.StudioTests.send
    get = test_studio.StudioTests.get
    item = {"name":"my alias", "id":"abc", "cookies":8}
    user = {"username":"realuser","user_id":"123"}

    def register(self):
        return browserless.connect_browser(self.user,"abc","my alias")

    def test_inventory_pagination_and_secret_filtering(self):
        def reply(r):
            offset = int(r.url.params["offset"])
            return httpx.Response(200,json=[{"name":str(i),"id":str(i),"cookieCount":8,"secret":"private"}
                                           for i in range(offset, min(offset+100,101))])
        with patch.dict(os.environ,BROWSERLESS_TOKEN="secret"), \
                patch.object(httpx, "Client", return_value=httpx.Client(transport=httpx.MockTransport(reply))), patch.object(profile,"session") as launch:
            result = self.post("/browserless/sync")
            self.assertEqual(len(result["profiles"]),101)
            self.assertNotIn("private", str(result))
            self.assertEqual(self.get("/browserless/profiles"),result)
            self.assertTrue(result["synced_at"])
            launch.assert_not_called()

    def test_alias_and_session_without_local_profile(self):
        ctx = MagicMock()
        ctx.cookies.return_value = [{"name":"sessionid","value":"opaque"},{"name":"ds_user_id","value":"123"}]
        page = ctx.pages[0]
        page.url = profile.HOME
        page.goto.return_value.status = 200
        with patch.object(browserless,"inventory",return_value={"abc":self.item}), \
             patch.object(profile,"persistent_context") as launch, patch.object(ops,"identify",return_value=self.user):
            launch.return_value.__enter__.return_value = ctx
            linked = self.post("/browserless/verify",{"id":"abc"})
            self.assertEqual(linked,self.post("/browserless/verify",{"id":"abc"}))
            stored = self.get("/accounts?environment=live")
            self.assertEqual(len(stored),1)
            self.assertEqual(stored[0]["cloud_name"],"my alias")
            self.assertNotIn("token",stored[0])
            with db.db() as c:
                connection = db.one(c, "SELECT * FROM connections WHERE cloud_id='abc'")
            with ops._open(stored[0],connection):
                pass
            launch.assert_called_with("my alias")
            self.assertFalse((db.DATA / "browser_profiles").exists())
            ctx.cookies.return_value[1]["value"]="999"
            self.post("/browserless/verify",{"id":"abc"},409)
            saved = self.get("/accounts/"+linked["account_id"])
            self.assertEqual((saved["status"],saved["external_id"]),("Review","123"))

    def test_disappearing_profile_and_duplicate_identity(self):
        aid=self.register()
        with self.assertRaises(Rejected):
            browserless.connect_browser(self.user,"other","new name")
        with patch.object(browserless,"inventory",return_value={}):
            self.post("/browserless/sync")
            self.post("/browserless/verify",{"id":"missing"},404)
        self.assertEqual(self.get("/accounts/"+aid)["status"],"Review")
        self.assertEqual(self.register(),aid)
        self.post("/accounts/"+aid+"/disconnect")
        self.assertEqual(self.get("/accounts/"+aid)["status"],"Disconnected")

    def test_voice_editor(self):
        fields=dict(account_id=self.register(),audience="Fans",voice="Warm",niche="Travel")
        self.post("/studio/voice",fields)
        self.post("/studio/voice",dict(fields,voice="Precise"))
        profiles=self.get("/studio/profiles")
        self.assertEqual([p["voice"] for p in profiles],["Precise"])

    def test_missing_login_and_challenge(self):
        ctx=MagicMock()
        page=MagicMock()
        ctx.cookies.return_value=[]
        with self.assertRaises(meta.ProviderError):
            profile.ensure_signed_in(ctx,page)
        ctx.cookies.return_value=[{"name":"sessionid","value":"s"},{"name":"ds_user_id","value":"123"}]
        page.url=profile.HOME+"challenge/"
        with self.assertRaises(meta.ProviderError):
            profile.ensure_signed_in(ctx,page)

    def test_no_legacy_password_fallback(self):
        with self.assertRaises(meta.ProviderError):
            meta.list_media({},{"login_method":"instagram","token":b"old"})

    def test_session_timeout_uses_plan_unless_configured(self):
        with patch.dict(os.environ, {"BROWSERLESS_TOKEN": "test"}):
            os.environ.pop("BROWSERLESS_TIMEOUT_MS", None)
            self.assertNotIn("timeout", parse_qs(urlsplit(browser_runtime._browserless_url("test")).query))
            os.environ["BROWSERLESS_TIMEOUT_MS"] = "600000"
            self.assertEqual(parse_qs(urlsplit(browser_runtime._browserless_url("test")).query)["timeout"], ["600000"])

    def test_endpoint(self):
        with patch.dict(os.environ,BROWSERLESS_TOKEN="token"):
            self.assertEqual(parse_qs(urlsplit(browser_runtime._browserless_url("alias +")).query)["profile"],["alias +"])
            with self.assertRaises(meta.ProviderError):
                browser_runtime._browserless_url()
            with patch.dict(os.environ,BROWSERLESS_ENDPOINT="wss://example.org"):
                with self.assertRaises(meta.ProviderError):
                    browser_runtime._browserless_url("foo")

    def test_identity_must_match_page_data(self):
        page=MagicMock(url=profile.HOME)
        with patch.object(ops,"_nav_username",return_value="realuser"), patch.object(ops,"_visit") as visit:
            for users in ({},{"123":{"username":"someone_else"}},{"444":{"username":"realuser"}}):
                visit.return_value=({}, {}, users)
                with self.assertRaises(meta.ProviderError):
                    ops.identify(page,"123")
            visit.return_value=({}, {}, {"123":{"username":"realuser","follower_count":8}})
            self.assertEqual(ops.identify(page,"123")["followers_count"],8)

    def test_failed_inventory_keeps_existing_account_and_redacts_token(self):
        aid=self.register()
        transport=httpx.MockTransport(lambda _: httpx.Response(401))
        with patch.dict(os.environ,BROWSERLESS_TOKEN="private_token"), \
             patch.object(httpx,"Client",return_value=httpx.Client(transport=transport)):
            result=self.post("/browserless/sync",{},502)
            self.assertNotIn("private_token", str(result))
        self.assertEqual(self.get("/accounts/"+aid)["status"],"Ready")

    def test_migration_preserves_history_and_requires_fresh_verification(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as work, patch.object(db,"DATA",Path(work)), patch.object(db,"MEDIA",Path(work)/"media"):
            with db.db(True) as c:
                for n in range(1,12):
                    sql=(Path(db.__file__).parent/"migrations"/f"{n:03}.sql").read_text()
                    c.executescript(sql)
                c.execute("PRAGMA user_version=11")
                c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,external_id)
                             VALUES ('old','live','realuser','Name','IN','Travel','English',10,0,0,'Ready','123')""")
                c.execute("INSERT INTO connections(account_id,token,scopes,expires) VALUES ('old',?,'[]','old')",(b"old",))
            db.migrate()
            with db.db() as c:
                self.assertEqual(db.one(c,"SELECT status FROM accounts")["status"],"Review")
            self.assertEqual(self.register(),"old")
            db.migrate()
            with db.db() as c:
                self.assertEqual(db.one(c,"SELECT status FROM accounts")["status"],"Ready")
                self.assertFalse(c.execute("pragma foreign_key_check").fetchall())
                self.assertEqual(c.execute("pragma integrity_check").fetchone()[0],"ok")

    def test_quota_failure_does_not_revoke_verified_profile(self):
        aid = self.register()
        with patch.object(browserless, "inventory", return_value={"abc": self.item}), \
                patch.object(profile, "session", side_effect=meta.BrowserCapacity()):
            result = self.post("/browserless/verify", {"id": "abc"}, 429)
        self.assertIn("limit", result["error"])
        self.assertEqual(self.get("/accounts/"+aid)["status"], "Ready")
        self.assertIsNone(self.get("/browserless/activity")["active"])
