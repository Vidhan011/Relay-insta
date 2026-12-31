"""Comment line breaks, rejected Browserless requests, long captions and Unknown outcome recovery."""
import contextlib
import os
import unittest
from unittest.mock import MagicMock, patch

from relay import browser_runtime, db as store, meta, worker
from relay.igbrowser import agent
from relay.planning import asset_issues
from tests import test_relay
from tests.test_igbrowser import FakePage


class MultilineTypingTests(unittest.TestCase):
    def type_text(self, value):
        page, inserted = FakePage(), []
        page.keyboard.insert_text = inserted.append
        agent.Executor(None, page, [value]).run("type", {"text": value})
        return page.typed, inserted

    def test_line_breaks_never_reach_the_keyboard_as_enter(self):
        typed, inserted = self.type_text("Great launch!\nSign up today")
        self.assertEqual((typed, inserted), ([], ["Great launch!\nSign up today"]))

    def test_single_line_comment_is_still_typed_key_by_key(self):
        self.assertEqual(self.type_text("Great launch!"), (["Great launch!"], []))


class ConnectionRejectionTests(unittest.TestCase):
    def failure(self, reason):
        pw = MagicMock()
        pw.__enter__.return_value.chromium.connect_over_cdp.side_effect = RuntimeError(reason)
        with patch.dict(os.environ, {"BROWSERLESS_TOKEN": "secret-token"}), \
                patch("playwright.sync_api.sync_playwright", return_value=pw):
            with self.assertRaises(meta.ProviderError) as raised:
                with browser_runtime.persistent_context("my profile"):
                    pass
        return raised.exception

    def test_rejected_request_fails_at_once_with_the_reason(self):
        for status in ("400 Bad Request", "401 Unauthorized", "403 Forbidden", "404 Not Found"):
            with self.subTest(status=status):
                error = self.failure(
                    f"WebSocket error: wss://production-sfo.browserless.io/ {status}\n\n"
                    "Bad query for secret-token and my profile\nmore\nCall log:\n - <ws connecting>")
                self.assertFalse(error.transient)
                self.assertIn(status.split()[0], str(error))
                self.assertIn("Bad query", str(error))
                self.assertNotIn("secret-token", str(error))
                self.assertNotIn("my profile", str(error))
                self.assertNotIn("Call log", str(error))

    def test_outages_stay_temporary(self):
        for reason in ("timeout 20000ms exceeded", "WebSocket error: x 503 Service Unavailable",
                       "WebSocket error: x 408 Request Timeout"):
            with self.subTest(reason=reason):
                self.assertTrue(self.failure(reason).transient)


class CaptionLengthTests(unittest.TestCase):
    cp = {"environment": "live", "options": {"rights_confirmed": True}}

    def issues(self, caption, disclosure="#ad Paid partnership"):
        asset = {"status": "Approved", "media_type": "image/jpeg", "rights_basis": "owned", "rights_until": None,
                 "disclosure_mode": "required", "disclosure": disclosure, "caption": caption,
                 "width": 1080, "height": 1080}
        return [i for i in asset_issues(asset, self.cp, "2026-12-31T10:00:00+00:00") if "2,200" in i]

    def test_caption_plus_disclosure_over_the_limit_is_blocked(self):
        self.assertEqual(len(self.issues("x" * 2190)), 1)

    def test_line_breaks_count_once(self):
        self.assertEqual(self.issues("a\r\n" * 1000, disclosure="#ad"), [])


class NotPostedTests(unittest.TestCase):
    setUp = test_relay.RelayTests.setUp
    get = test_relay.RelayTests.get
    post = test_relay.RelayTests.post
    campaign = test_relay.RelayTests.campaign
    plan = test_relay.RelayTests.plan
    upload = test_relay.RelayTests.upload
    start_live_job = test_relay.RelayTests.start_live_job

    @contextlib.contextmanager
    def unknown_job(self, second=False, error=None):
        outcomes = [error or meta.ProviderError("Could not tell.", uncertain=True), "99_111", "98_222"]
        with patch.dict(os.environ, {"META_LIVE_ENABLED": "1", "META_TOKEN_KEY": "test"}), \
                patch.object(meta, "configured", return_value=True), \
                patch.object(meta, "verify", return_value={}), \
                patch.object(meta, "create_media", side_effect=outcomes):
            cid = self.start_live_job(second=second)
            with store.db(True) as c:
                c.execute("UPDATE jobs SET due=? WHERE campaign_id=?", (store.stamp(-10), cid))
            worker.tick()
            job = next(j for j in self.get(f"/campaigns/{cid}")["jobs"] if j["state"] == "Unknown outcome")
            yield cid, job["id"]

    def detail(self, jid):
        return self.get("/jobs/" + jid)

    def test_checked_job_can_be_marked_not_posted_and_retried(self):
        with self.unknown_job() as (cid, jid):
            self.assertTrue(self.detail(jid)["can_mark_not_posted"])
            self.post(f"/jobs/{jid}/not-posted", {"confirm": "NOT POSTED"})
            job = self.detail(jid)
            self.assertEqual((job["state"], job["can_retry"], job["publish_started"]), ("Failed", True, 0))
            self.post(f"/jobs/{jid}/retry", {"confirm": "PUBLISH LIVE"})
            with store.db(True) as c:
                c.execute("UPDATE jobs SET due=? WHERE id=?", (store.stamp(-10), jid))
            worker.tick()
            self.assertEqual(self.detail(jid)["state"], "Verified")

    def test_marking_needs_confirmation(self):
        with self.unknown_job() as (cid, jid):
            self.post(f"/jobs/{jid}/not-posted", {}, code=409)
            self.assertEqual(self.detail(jid)["state"], "Unknown outcome")

    def test_a_recorded_post_cannot_be_marked_not_posted(self):
        with self.unknown_job() as (cid, jid):
            with store.db(True) as c:
                c.execute("UPDATE jobs SET external_id='1_2' WHERE id=?", (jid,))
            self.assertFalse(self.detail(jid)["can_mark_not_posted"])
            self.post(f"/jobs/{jid}/not-posted", {"confirm": "NOT POSTED"}, code=409)

    def test_paused_campaign_offers_retry_after_resume(self):
        with self.unknown_job(second=True, error=meta.BrowserInterrupted()) as (cid, jid):
            self.post(f"/jobs/{jid}/not-posted", {"confirm": "NOT POSTED"})
            self.assertEqual(self.get(f"/campaigns/{cid}")["state"], "Paused")
            self.assertFalse(self.detail(jid)["can_retry"])
            self.post(f"/campaigns/{cid}/resume")
            self.assertTrue(self.detail(jid)["can_retry"])


if __name__ == "__main__":
    unittest.main()
