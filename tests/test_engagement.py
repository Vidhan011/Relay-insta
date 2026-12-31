"""Engagement: comment replies, auto-reply rules, person-written comments. Claude and Meta are mocked."""
import os
import unittest
from unittest.mock import patch

from relay import db as store, meta
from relay.studio import claude, engagement
from tests import test_studio

REPLY = {"message": "Thank you so much!", "tone": "warm", "flag": "none"}


class EngagementTests(unittest.TestCase):
    setUp = test_studio.StudioTests.setUp
    get, send, post = test_studio.StudioTests.get, test_studio.StudioTests.send, test_studio.StudioTests.post

    def claude_reply(self, **overrides):
        return patch.object(claude, "ask_json", return_value={**REPLY, **overrides})

    def sim_post(self):
        with store.db() as c:
            account = store.one(c, """SELECT assignments.account_id FROM jobs JOIN assignments ON assignments.id=jobs.assignment_id
                                      WHERE jobs.state='Verified' AND jobs.external_id IS NOT NULL LIMIT 1""")["account_id"]
        self.assertGreater(self.post(f"/engagement/accounts/{account}/sync")["synced"], 0)
        return self.get(f"/engagement/posts?account_id={account}")[0]

    def items(self, status):
        return self.get(f"/engagement/items?status={status}")

    def test_simulated_comment_reply_needs_approval_then_sends(self):
        post = self.sim_post()
        self.post(f"/engagement/posts/{post['id']}/simulate", {"text": "Beautiful", "username": "fan_one"}, 201)
        with self.claude_reply():
            engagement.draft_next()
        item = self.items("review")[0]
        self.assertEqual((item["status"], item["message"], item["comment_text"], item["auto"]), ("Pending", "Thank you so much!", "Beautiful", 0))
        self.post(f"/engagement/items/{item['id']}/approve", {"message": "Thank you, that means a lot!"})
        engagement.send_next()
        sent = self.items("sent")[0]
        self.assertEqual((sent["message"], sent["external_id"]), ("Thank you, that means a lot!", "sim-" + item["id"]))

    def test_auto_reply_sends_safe_replies_holds_flagged_and_respects_cap(self):
        post = self.sim_post()
        self.send("PATCH", f"/engagement/posts/{post['id']}", {"auto_reply": True, "daily_cap": 1})
        for text in ("Beautiful", "Lovely"):
            self.post(f"/engagement/posts/{post['id']}/simulate", {"text": text}, 201)
        with self.claude_reply():
            engagement.draft_next()   # within cap -> auto-approved
            engagement.draft_next()   # cap reached -> waits for a person
        self.assertEqual(len(self.items("queued")), 1)
        self.assertEqual(self.items("review")[0]["comment_text"], "Lovely")
        self.post(f"/engagement/posts/{post['id']}/simulate", {"text": "My knee hurts, keep squatting?"}, 201)
        self.send("PATCH", f"/engagement/posts/{post['id']}", {"daily_cap": 10})
        with self.claude_reply(flag="health"):
            engagement.draft_next()
        flagged = next(i for i in self.items("review") if i["flag"] == "health")
        self.assertEqual((flagged["status"], flagged["auto"]), ("Pending", 0))
        with store.db(True) as c:
            store.set_setting(c, "emergency", 1)
        self.assertFalse(engagement.send_next())  # emergency stop blocks sending
        with store.db(True) as c:
            store.set_setting(c, "emergency", 0)
        self.assertTrue(engagement.send_next())
        self.assertEqual(len(self.items("sent")), 1)

    def test_claude_unavailable_leaves_reply_for_a_person(self):
        post = self.sim_post()
        self.post(f"/engagement/posts/{post['id']}/simulate", {"text": "Beautiful"}, 201)
        with patch.dict(os.environ, {"RELAY_CLAUDE_ENABLED": ""}):
            engagement.draft_next()
        item = self.items("review")[0]
        self.assertEqual(item["status"], "Pending")
        self.assertIn("Write the reply yourself", item["error"])
        self.post(f"/engagement/items/{item['id']}/approve", {"message": ""}, 400)

    def live_account(self):
        with store.db(True) as c:
            c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,kind,external_id)
                         VALUES ('ig-live','live','thatldragoguy','thatldragoguy','x','x','x',0,0,0,'Ready','Professional','1784')""")
            c.execute("INSERT INTO connections(account_id,token,scopes,expires,login_method,cloud_name,cloud_id) VALUES (?,?,?,?,?,?,?)",
                      ("ig-live", meta.cipher().encrypt(b"tok"), "[]", "9999-12-31T23:59:59+00:00", "browserless","alias","key"))

    def test_slow_sync_blocks_other_tabs_and_profiles(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        self.live_account()
        entered, release = Event(), Event()

        def slow(*args):
            entered.set()
            if not release.wait(5):
                raise TimeoutError
            return [{"id":"one","caption":"Loaded once"}]

        with patch.object(meta, "list_media", side_effect=slow) as listing, ThreadPoolExecutor(1) as pool:
            future = pool.submit(engagement.sync_posts, "ig-live")
            try:
                self.assertTrue(entered.wait(3))
                activity = self.get("/browserless/activity")["active"]
                self.assertIn("@thatldragoguy", activity["label"])
                self.post("/engagement/accounts/ig-live/sync", code=409)
                self.post("/browserless/verify", {"id":"different"}, 409)
                self.post("/browserless/sync", code=409)
                self.assertEqual(self.get("/engagement/posts?environment=live&account_id=ig-live"), [])
            finally:
                release.set()
            self.assertEqual(future.result()["synced"], 1)
            self.assertIsNone(self.get("/browserless/activity")["active"])
            self.assertTrue(self.post("/engagement/accounts/ig-live/sync")["cached"])
            listing.assert_called_once()
        self.assertEqual(self.get("/engagement/posts?environment=live&account_id=ig-live")[0]["caption"],"Loaded once")
        self.assertEqual(self.get("/engagement/posts?environment=live&account_id=other"), [])
        account = self.get("/engagement/accounts?environment=live")[0]
        self.assertTrue(account["posts_synced_at"])
        self.assertEqual(account["posts_sync_count"],1)

    def test_failed_refresh_preserves_cache_and_releases_guard(self):
        self.live_account()
        path = "/engagement/accounts/ig-live/sync"
        with patch.object(meta, "list_media", return_value=[{"id":"one","caption":"Saved"}]):
            self.post(path)
        with store.db(True) as c:
            c.execute("UPDATE accounts SET posts_synced_at=? WHERE id='ig-live'", (store.stamp(-40),))
        with patch.object(meta, "list_media", side_effect=RuntimeError("private token")):
            self.post(path, code=502)
        account = self.get("/engagement/accounts?environment=live")[0]
        self.assertIn("Could not refresh",account["posts_sync_error"])
        self.assertNotIn("private token",str(account))
        self.assertIsNone(self.get("/browserless/activity")["active"])
        self.assertEqual(self.get("/engagement/posts?environment=live")[0]["caption"], "Saved")
        with patch.object(meta, "list_media", return_value=[]):
            self.assertEqual(self.post(path)["synced"], 0)
        self.assertIsNone(self.get("/engagement/accounts?environment=live")[0]["posts_sync_error"])

    def test_inbox_filtered_before_pagination(self):
        post = self.sim_post()
        self.post(f"/engagement/posts/{post['id']}/simulate", {"text":"Hi"},201)
        self.assertEqual(len(self.items("review&account_id="+post["account_id"])),1)
        self.assertEqual(self.items("review&account_id=other"),[])

    def test_live_requires_connected_account_and_live_flag(self):
        self.live_account()
        account = self.get("/engagement/accounts?environment=live")[0]
        self.assertEqual(account["comment_issue"], "")
        with store.db(True) as c:  # a live account whose connection row is gone cannot comment
            c.execute("DELETE FROM connections WHERE account_id='ig-live'")
            issue = engagement.comment_issue(c, store.one(c, "SELECT * FROM accounts WHERE id='ig-live'"))
        self.assertEqual(issue, "Verify the Browserless profile in Accounts.")
        with store.db(True) as c:
            c.execute("INSERT INTO connections(account_id,token,scopes,expires,login_method,cloud_name,cloud_id) VALUES (?,?,?,?,?,?,?)",
                      ("ig-live", meta.cipher().encrypt(b"tok"), "[]", "9999-12-31T23:59:59+00:00", "browserless","alias","key"))
        with patch.object(meta, "list_media", return_value=[{"id": "555", "caption": "Sunset", "permalink": "https://instagram.com/p/x"}]):
            self.post("/engagement/accounts/ig-live/sync")
        post = self.get("/engagement/posts?environment=live")[0]
        self.send("PATCH", f"/engagement/posts/{post['id']}", {"watched": True})
        comments = [{"id": "1", "text": "Beautiful", "username": "fan"},
                    {"id": "2", "text": "thanks", "username": "thatldragoguy"},
                    {"id": "3", "text": "Nice", "username": "fan2", "replies": [{"username": "thatldragoguy"}]}]
        with patch.object(meta, "list_comments", return_value=comments):
            self.assertEqual(engagement.poll_post(post["id"]), 1)   # own and already-answered comments skipped
            self.assertEqual(engagement.poll_post(post["id"]), 0)   # no duplicates
        with self.claude_reply():
            engagement.draft_next()
        item = self.items("review&environment=live")[0]
        self.post(f"/engagement/items/{item['id']}/approve")
        with patch.object(meta, "reply_comment", return_value="777") as reply:
            self.assertFalse(engagement.send_next())                # META_LIVE_ENABLED is off
            with patch.dict(os.environ, {"META_LIVE_ENABLED": "1"}):
                self.assertTrue(engagement.send_next())
        self.assertEqual(reply.call_args.args[:3], ("555", "1", "Thank you so much!"))
        self.assertEqual(self.items("sent&environment=live")[0]["external_id"], "777")

    def test_comment_by_link_is_person_written_and_unknown_outcomes_are_not_retried(self):
        self.live_account()
        link = "https://www.instagram.com/wbba.official/p/DO6Y7oZkcy2/"
        self.post("/engagement/comment-by-link", {"account_id": "ig-live", "url": "https://example.com/x", "message": "Hi", "confirm": True}, 400)
        self.post("/engagement/comment-by-link", {"account_id": "ig-live", "url": link, "message": "Beautiful"}, 400)  # confirm required
        with patch.object(meta, "media_info_by_url", return_value=("9001", link, "caption", "wbba.official")) as lookup:
            self.post("/engagement/comment-by-link", {"account_id": "ig-live", "url": link, "message": "Beautiful", "confirm": True}, 201)
        self.assertEqual(lookup.call_args.args[2], link)
        post = self.get("/engagement/posts?environment=live")[0]
        self.send("PATCH", f"/engagement/posts/{post['id']}", {"auto_reply": True}, 400)  # not your post
        with patch.dict(os.environ, {"META_LIVE_ENABLED": "1"}), \
             patch.object(meta, "create_comment", side_effect=meta.ProviderError("timeout", uncertain=True)) as create:
            engagement.send_next()
        self.assertEqual(create.call_args.args[:2], ("9001", "Beautiful"))
        failed = self.items("review&environment=live")[0]
        self.assertTrue(failed["error"].startswith("Unknown outcome"))
        self.post(f"/engagement/items/{failed['id']}/approve", code=409)

    def test_one_connected_account_can_comment_on_anothers_post(self):
        self.live_account()
        with store.db(True) as c:
            c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,kind,external_id)
                         VALUES ('ig-two','live','syntx.dev','syntx.dev','x','x','x',0,0,0,'Ready','Professional','1785')""")
            c.execute("INSERT INTO connections(account_id,token,scopes,expires,login_method,cloud_name,cloud_id) VALUES (?,?,?,?,?,?,?)",
                      ("ig-two", meta.cipher().encrypt(b"tok2"), "[]", "9999-12-31T23:59:59+00:00", "browserless","alias2","key2"))
        with patch.object(meta, "list_media") as listing, patch.object(meta, "media_info_by_url",
                                                                       return_value=("9001", "https://www.instagram.com/syntx.dev/p/DQ6iBFLDaG_/", "caption", "syntx.dev")) as lookup:
            self.post("/engagement/comment-by-link", {"account_id": "ig-live", "url": "https://www.instagram.com/syntx.dev/p/DQ6iBFLDaG_/",
                                                      "message": "Beautiful", "confirm": True}, 201)
        listing.assert_not_called()
        queued = self.items("queued&environment=live")
        self.assertEqual([(i["account_id"], i["message"]) for i in queued], [("ig-live", "Beautiful")])
        post = self.get("/engagement/posts?environment=live")[0]
        self.assertFalse(post["owned"])  # so it is never watched or auto-replied


if __name__ == "__main__":
    unittest.main()
