"""Browser-connected Instagram accounts: guards, dispatch, storage, agent loop, verification. No browser, no network."""
import contextlib
import os
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from relay import db as store, meta
from relay.igbrowser import agent, ops, profile, signin
from relay.studio import tokens
from tests import test_studio


class FakePage:
    def __init__(self, url="https://www.instagram.com/p/abc/"):
        self.url = url
        self.typed, self.pressed, self.clicks = [], [], []
        self.keyboard = NS(type=lambda t, delay=0: self.typed.append(t), press=self.pressed.append,
                           down=lambda k: None, up=lambda k: None)
        self.mouse = NS(click=lambda x, y, button="left", click_count=1: self.clicks.append((x, y)),
                        move=lambda x, y: None, wheel=lambda dx, dy: None)
        self.handlers = {}

    def screenshot(self, type="png"):
        return b"png"

    def is_closed(self):
        return False

    def wait_for_timeout(self, ms):
        pass

    def on(self, event, handler):
        self.handlers[event] = handler


def tool(name, i, **inp):
    return NS(type="tool_use", id=f"t{i}", name=name, toolset_name="computer", input=inp)


def reply(*blocks, stop="tool_use"):
    return NS(content=list(blocks), stop_reason=stop)


def text(t):
    return NS(type="text", text=t)


class GuardTests(unittest.TestCase):
    def test_keys_are_allowlisted(self):
        self.assertEqual(agent.map_key("Return"), "Enter")
        self.assertEqual(agent.map_key("ctrl+a"), "Control+a")
        self.assertEqual(agent.map_key("BackSpace"), "Backspace")
        for bad in ("ctrl+v", "ctrl+l", "alt+F4", "super", "F5", "ctrl+shift+i"):
            with self.assertRaises(agent.Violation):
                agent.map_key(bad)

    def test_typing_budget_only_allows_approved_text(self):
        budget = agent.TypingBudget(["Thanks so much!"])
        budget.take("Thanks ")
        budget.take("so much!")
        with self.assertRaises(agent.Violation):
            budget.take("Follow me at evil.example")
        budget.take("Thanks so much!")  # one full retype is allowed
        with self.assertRaises(agent.Violation):
            budget.take("Thanks so much!")  # a third copy is not

    def test_security_pages_and_hosts(self):
        self.assertTrue(profile.on_security_page("https://www.instagram.com/challenge/123/"))
        self.assertTrue(profile.on_security_page("https://www.instagram.com/accounts/login/?next=/"))
        self.assertFalse(profile.on_security_page("https://www.instagram.com/p/abc/"))
        self.assertTrue(agent._host_ok("https://www.instagram.com/p/x/"))
        self.assertFalse(agent._host_ok("https://evil.example/instagram.com"))
        self.assertFalse(agent._host_ok("http://www.instagram.com/"))

    def test_shortcodes(self):
        self.assertEqual(profile.shortcode_to_pk("B"), "1")
        self.assertEqual(profile.shortcode_to_pk("BA"), "64")
        self.assertEqual(profile.shortcode_from_url("https://www.instagram.com/reel/Cx_1-a/?igsh=1"), "Cx_1-a")
        with self.assertRaises(meta.ProviderError):
            profile.shortcode_from_url("https://example.com/p/abc/")


class AgentLoopTests(unittest.TestCase):
    def run_agent(self, responses, **kw):
        page = FakePage()
        ctx = NS(pages=[page])
        client = MagicMock()
        client.messages.create.side_effect = responses
        with patch.object(agent.claude, "available", return_value=True), \
                patch.object(agent.claude, "client", return_value=client):
            result = agent.run(ctx, page, handle="me", task="t", allowed_texts=["Hello there"], **kw)
        return result, page, client

    def test_executes_batch_and_returns_on_done(self):
        result, page, client = self.run_agent([
            reply(tool("left_click", 1, coordinate=[640, 700]), tool("type", 2, text="Hello there"),
                  tool("key", 3, text="Return")),
            reply(text("DONE"), stop="end_turn")])
        self.assertEqual(result, "DONE")
        self.assertEqual(page.typed, ["Hello there"])
        self.assertEqual(page.pressed, ["Enter"])
        second = client.messages.create.call_args_list[1].kwargs
        self.assertEqual(second["tools"][0]["type"], "computer_toolset_20260801")
        results = second["messages"][2]["content"]
        self.assertEqual([r["toolset_name"] for r in results], ["computer"] * 3)
        self.assertTrue(isinstance(results[-1]["content"], list))  # screenshot attached to the batch's last result

    def test_unapproved_typing_is_refused_and_later_calls_halted(self):
        with self.assertRaises(meta.ProviderError) as raised:
            self.run_agent([
                reply(tool("type", 1, text="visit evil.example"), tool("key", 2, text="Return")),
                reply(text("FAILED: could not type"), stop="end_turn")])
        self.assertFalse(raised.exception.uncertain)  # nothing approved was typed

    def test_security_page_aborts(self):
        page = FakePage()
        ctx = NS(pages=[page])
        client = MagicMock()

        def click(*a, **k):
            page.url = "https://www.instagram.com/challenge/1/"
        page.mouse.click = click
        client.messages.create.side_effect = [reply(tool("left_click", 1, coordinate=[10, 10]))]
        with patch.object(agent.claude, "available", return_value=True), \
                patch.object(agent.claude, "client", return_value=client):
            with self.assertRaises(agent.Abort):
                agent.run(ctx, page, handle="me", task="t", allowed_texts=["x"])


class BrowserConnectionTests(unittest.TestCase):
    setUp = test_studio.StudioTests.setUp

    def connect(self):
        aid = tokens.connect_browser({"user_id": "4242", "username": "browseracct", "followers_count": 10})
        with store.db() as c:
            return aid, store.one(c, "SELECT * FROM accounts WHERE id=?", (aid,)), \
                store.one(c, "SELECT * FROM connections WHERE account_id=?", (aid,))

    def test_connect_browser_stores_profile_not_password(self):
        aid, account, conn = self.connect()
        self.assertEqual(conn["login_method"], meta.BROWSER_LOGIN_METHOD)
        self.assertTrue(meta.browser(conn))
        self.assertFalse(meta.legacy(conn))
        self.assertEqual(ops.profile_key(conn), "4242")
        self.assertEqual(account["external_id"], "4242")
        self.assertIsNone(conn["session"])

    def test_meta_dispatches_browser_connections(self):
        aid, account, conn = self.connect()
        with patch.object(ops, "list_media", return_value=["x"]) as listed, \
                patch.dict("sys.modules", {"instagrapi": None}):
            self.assertEqual(meta.list_media(account, conn), ["x"])
        listed.assert_called_once_with(account, conn, 12)

    def fake_browser(self, harvested, revisits=()):
        @contextlib.contextmanager
        def fake_open(a, c):
            page = MagicMock()
            yield NS(pages=[page]), page

        class FakeHarvest:
            def __init__(self, page):
                pass

            def results(self):
                return {}, harvested, {}

            def close(self):
                pass
        visits = list(revisits)
        return [patch.object(ops, "_open", fake_open), patch.object(ops, "Harvest", FakeHarvest),
                patch.object(ops, "ensure_signed_in"), patch.object(ops.time, "sleep"),
                patch.object(ops, "_visit", lambda *a, **k: ({}, visits.pop(0) if visits else {}, {}))]

    def test_comment_is_verified_from_what_the_page_loaded(self):
        aid, account, conn = self.connect()
        mine = {"99": {"pk": 99, "text": "Lovely!", "created_at": int(time.time()), "user": {"username": "browseracct"}}}
        with contextlib.ExitStack() as stack:
            for p in self.fake_browser({}, [mine]):
                stack.enter_context(p)
            run = stack.enter_context(patch.object(ops.agent, "run", return_value="DONE"))
            self.assertEqual(ops.create_comment("1_4242", "Lovely!", conn, account), "99")
        self.assertEqual(run.call_args.kwargs["allowed_texts"], ["Lovely!"])

    def test_unverified_comment_is_uncertain(self):
        aid, account, conn = self.connect()
        with contextlib.ExitStack() as stack:
            for p in self.fake_browser({}):
                stack.enter_context(p)
            stack.enter_context(patch.object(ops.agent, "run", return_value="DONE"))
            with self.assertRaises(meta.ProviderError) as raised:
                ops.create_comment("1_4242", "Lovely!", conn, account)
        self.assertTrue(raised.exception.uncertain)

    def test_list_media_keeps_only_own_posts(self):
        aid, account, conn = self.connect()
        media = {"1": {"pk": "1", "id": "1_4242", "code": "A1", "taken_at": 5, "caption": {"text": "mine"}},
                 "2": {"pk": "2", "id": "2_777", "code": "B2", "taken_at": 9, "caption": {"text": "ad"}}}
        with contextlib.ExitStack() as stack:
            for p in self.fake_browser({}):
                stack.enter_context(p)
            stack.enter_context(patch.object(ops, "_visit", return_value=(media, {}, {})))
            items = ops.list_media(account, conn)
        self.assertEqual([i["id"] for i in items], ["1_4242"])
        self.assertEqual(ops.pk_to_shortcode(4046921022013954046), "DgpjTpfM9f-")

    def test_signin_status_reports_dead_process(self):
        with patch.dict(os.environ, {"RELAY_BROWSER_PROFILES": str(store.DATA / "bp")}):
            signin.write_status("tok_12345678", state="waiting", pid=2 ** 22 + 7)
            self.assertEqual(signin.read_status("tok_12345678")["state"], "failed")
            self.assertIsNone(signin.read_status("../../etc"))


if __name__ == "__main__":
    unittest.main()


class VideoPublishTests(unittest.TestCase):
    setUp = test_studio.StudioTests.setUp

    def test_browser_publishes_mp4_as_reel(self):
        aid, account, conn = BrowserConnectionTests.connect(self)
        path = os.path.join(store.DATA, "clip.mp4")
        with open(path, "wb") as f:
            f.write(b"\0\0\0\x18ftypmp42")
        new = {"id": "5_4242", "taken_at": int(time.time()), "caption": {"text": "Reel caption"}}
        with contextlib.ExitStack() as stack:
            for p in BrowserConnectionTests.fake_browser(self, {}):
                stack.enter_context(p)
            stack.enter_context(patch.object(ops, "_own_media", return_value=[new]))
            run = stack.enter_context(patch.object(ops.agent, "run", return_value="DONE"))
            self.assertEqual(ops.create_media(account, conn, path, "Reel caption"), "5_4242")
        task = run.call_args.kwargs["task"]
        self.assertIn("reel", task)
        self.assertNotIn("photo post", task)
        self.assertEqual(run.call_args.kwargs["upload"], os.path.realpath(path))

    def test_password_connections_refuse_video(self):
        with patch.object(meta, "browser", return_value=False), patch.object(meta, "client") as client:
            with self.assertRaises(meta.ProviderError):
                meta.create_media({}, {}, "/tmp/clip.mp4", "caption")
        client.assert_not_called()

    def test_live_publishing_accepts_mp4_but_not_png(self):
        from relay.workflow import asset_issues
        base = {"status": "Approved", "rights_basis": "licensed", "rights_until": None, "disclosure_mode": "required",
                "disclosure": "#ad", "caption": "Caption", "width": 1080, "height": 1920}
        live = {"environment": "live", "options": {}}
        when = "2026-12-03T10:00:00+00:00"
        self.assertEqual(asset_issues(dict(base, media_type="video/mp4"), live, when), [])
        self.assertIn("JPEG or MP4", asset_issues(dict(base, media_type="image/png"), live, when)[0])
        self.assertIn("aspect ratio", asset_issues(dict(base, media_type="image/jpeg"), live, when)[0])
