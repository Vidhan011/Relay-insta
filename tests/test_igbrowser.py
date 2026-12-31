"""Browser-connected Instagram accounts: guards, dispatch, storage, agent loop, verification. No browser, no network."""
import contextlib
import os
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from relay import db as store, meta
from relay.igbrowser import agent, ops, profile
from relay import browserless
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

    def locator(self, selector):
        raise ops.PlaywrightError("No composer controls")

    def screenshot(self, type="png"):
        return b"png"

    def is_closed(self):
        return False

    def wait_for_timeout(self, ms):
        pass

    def on(self, event, handler):
        self.handlers[event] = handler


def tool(name, i, **inp):
    return NS(type="tool_use", id=f"t{i}", name=name, input=inp)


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
    def test_openrouter_wire_request_uses_only_op_key(self):
        import httpx2
        import json
        calls = []

        def respond(request):
            calls.append(request)
            return httpx2.Response(200, json={
                "id": "msg_test", "type": "message", "role": "assistant",
                "model": agent.claude.MODEL, "stop_reason": "end_turn",
                "content": [{"type": "text", "text": "DONE"}],
                "usage": {"input_tokens": 5, "output_tokens": 1}})

        sdk = agent.claude.anthropic.Anthropic
        with httpx2.Client(transport=httpx2.MockTransport(respond)) as http, \
                patch.dict(os.environ, {"OP_API_KEY": "router-test", "ANTHROPIC_API_KEY": "unused"}), \
                patch.object(agent.claude, "_client", None), \
                patch.object(agent.claude.anthropic, "Anthropic", side_effect=lambda **kw: sdk(http_client=http, **kw)):
            page = FakePage()
            agent.run(NS(pages=[page]), page, handle="me", task="test", allowed_texts=[])
        self.assertEqual(len(calls), 1)
        request = calls[0]
        self.assertEqual(str(request.url), "https://openrouter.ai/api/v1/messages")
        self.assertEqual(request.headers["authorization"], "Bearer router-test")
        self.assertNotIn("x-api-key", request.headers)
        self.assertEqual(json.loads(request.content)["model"], "anthropic/claude-haiku-5.5")

    def run_agent(self, responses, **kw):
        page = FakePage()
        ctx = NS(pages=[page])
        client = MagicMock()
        client.messages.create.side_effect = responses
        with patch.object(agent.claude, "available", return_value=True), \
                patch.object(agent.claude, "client", return_value=client):
            result = agent.run(ctx, page, handle="me", task="t", allowed_texts=["Hello there"], **kw)
        return result, page, client

    def test_bad_request_is_sanitized_and_not_retried(self):
        import anthropic
        response = NS(status_code=400, headers={"request-id": "req_test"}, request=MagicMock())
        error = anthropic.BadRequestError("credit balance too low private-data", response=response, body=None)
        with self.assertRaises(meta.ProviderError) as raised:
            self.run_agent([error])
        self.assertFalse(raised.exception.transient)
        self.assertIn("HTTP 400", str(raised.exception))
        self.assertIn("billing", str(raised.exception))
        self.assertNotIn("private-data", str(raised.exception))

    def test_executes_batch_and_returns_on_done(self):
        result, page, client = self.run_agent([
            reply(tool("left_click", 1, coordinate=[640, 700]), tool("type", 2, text="Hello there"),
                  tool("key", 3, text="Return")),
            reply(text("DONE"), stop="end_turn")])
        self.assertEqual(result, "DONE")
        self.assertEqual(page.typed, ["Hello there"])
        self.assertEqual(page.pressed, ["Enter"])
        second = client.messages.create.call_args_list[1].kwargs
        self.assertIn("left_click", {t["name"] for t in second["tools"]})
        results = second["messages"][2]["content"]
        self.assertTrue(all("toolset_name" not in r for r in results))
        self.assertTrue(isinstance(results[-1]["content"], list))  # screenshot attached to the batch's last result

    def test_unapproved_typing_is_refused_and_later_calls_halted(self):
        with self.assertRaises(meta.ProviderError) as raised:
            self.run_agent([
                reply(tool("type", 1, text="visit evil.example"), tool("key", 2, text="Return")),
                reply(text("FAILED: could not type"), stop="end_turn")])
        self.assertFalse(raised.exception.uncertain)  # nothing approved was typed

    def test_quick_photo_setup_stops_before_next(self):
        page = FakePage()
        dialog, create, select = MagicMock(), MagicMock(), MagicMock()
        dialog.count.side_effect = [0, 0, 1]  # no popup, no open composer, then the composer
        dialog.filter.return_value.get_by_text.return_value = select
        page.get_by_role = MagicMock()
        page.locator = MagicMock(side_effect=[dialog, create])
        page.get_by_text = MagicMock()
        chooser = MagicMock()
        select.click.side_effect = lambda **kw: page.handlers["filechooser"](chooser)
        executor = agent.Executor(NS(pages=[page]), page, [], "poster.jpg")
        with patch.object(agent.Path, "read_bytes", return_value=b"approved"):
            executor.prepare_photo()
        create.click.assert_called_once()
        chooser.set_files.assert_called_once()
        self.assertTrue(executor.crop_pending)
        self.assertFalse(executor.past_crop)
        self.assertEqual(page.clicks, [])

    def test_long_caption_uses_one_approved_input(self):
        page = FakePage()
        page.keyboard.insert_text = MagicMock()
        caption = "Heading 👀\n" + "Approved caption " * 50
        executor = agent.Executor(NS(pages=[page]), page, [caption], "poster.jpg")
        executor.run("type", {"text": caption})
        with self.assertRaises(agent.Violation):
            executor.run("type", {"text": "Unapproved text " * 10})
        page.keyboard.insert_text.assert_called_once_with(caption)

    def test_timeout_is_distinguished_from_browser_closure(self):
        with patch.object(ops, "_open", side_effect=ops.PlaywrightTimeout("private token")):
            with self.assertRaisesRegex(meta.BrowserInterrupted, "timed out") as exc:
                with ops._action_session({}, {}):
                    self.fail("unexpected session")
        self.assertNotIn("private", str(exc.exception))

    def test_crop_selection_discards_stale_click_and_confirms_failure(self):
        page = FakePage()
        dialog = MagicMock()
        dialog.get_by_text.side_effect = lambda text, **kw: NS(is_visible=lambda: text != "Share", click=MagicMock())
        client = MagicMock()
        client.messages.create.side_effect = [
            reply(tool("left_click", 1, coordinate=[1, 2]), tool("left_click", 2, coordinate=[3, 4])),
            reply(text("FAILED: poster is clipped"), stop="end_turn")]
        def upload(*args, **kw):
            page.clicks.append(args)
            page.handlers["filechooser"](MagicMock())
        page.mouse.click = upload
        with patch.object(agent.claude, "available", return_value=True), patch.object(agent.claude, "client", return_value=client), \
                patch.object(agent.Executor, "crop_dialog", return_value=dialog), patch.object(agent.Path, "read_bytes", return_value=b"photo"):
            with self.assertRaises(meta.BeforePublish):
                agent.run(NS(pages=[page]), page, handle="me", task="test", allowed_texts=[], upload="poster.jpg")
        self.assertEqual(len(page.clicks), 1)
        dialog.get_by_text.assert_any_call("Original", exact=True)

    def test_model_claim_alone_cannot_enable_retry(self):
        with self.assertRaises(meta.ProviderError) as exc:
            self.run_agent([reply(text("FAILED: stopped at Crop, nothing posted"), stop="end_turn")], upload="poster.jpg")
        self.assertNotIsInstance(exc.exception, meta.BeforePublish)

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
        aid = browserless.connect_browser({"user_id": "4242", "username": "browseracct", "followers_count": 10}, "id1", "alias")
        with store.db() as c:
            return aid, store.one(c, "SELECT * FROM accounts WHERE id=?", (aid,)), \
                store.one(c, "SELECT * FROM connections WHERE account_id=?", (aid,))

    def test_connect_browser_stores_profile_not_password(self):
        aid, account, conn = self.connect()
        self.assertEqual(conn["login_method"], meta.BROWSER_LOGIN_METHOD)
        self.assertTrue(meta.browser(conn))
        self.assertEqual(conn["cloud_name"], "alias")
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

class VideoPublishTests(unittest.TestCase):
    setUp = test_studio.StudioTests.setUp

    def test_portrait_instructions_preserve_original(self):
        from PIL import Image
        _, account, conn = BrowserConnectionTests.connect(self)
        path = os.path.join(store.DATA, "poster.jpg")
        Image.new("RGB", (1080, 1350)).save(path)
        with contextlib.ExitStack() as stack:
            for p in BrowserConnectionTests.fake_browser(self, {}):
                stack.enter_context(p)
            run = stack.enter_context(patch.object(ops.agent, "run", side_effect=meta.BeforePublish("Stopped", "image_crop")))
            with self.assertRaises(meta.BeforePublish):
                ops.create_media(account, conn, path, "Poster")
        task = run.call_args.kwargs["task"]
        self.assertIn("Original", task)
        self.assertIn("4:5", task)
        self.assertIn("1080 by 1350", task)

    def test_closed_page_reconciles_once_without_republishing(self):
        from PIL import Image
        _, account, conn = BrowserConnectionTests.connect(self)
        path = os.path.join(store.DATA, "poster.jpg")
        Image.new("RGB", (80, 100)).save(path)
        post = {"id":"12_4242", "taken_at":1000, "caption":{"text":"Caption"}}
        for candidate in [post, dict(post, taken_at=999), dict(post, id="12_777"),
                          dict(post, caption={"text":"Caption plus"}), None]:
            with self.subTest(candidate=candidate), contextlib.ExitStack() as stack:
                pages = []
                @contextlib.contextmanager
                def opened(*args):
                    page = MagicMock()
                    page.is_closed.return_value = False
                    page.wait_for_timeout.side_effect = ops.PlaywrightError("Target closed token=private")
                    pages.append(page)
                    yield NS(pages=[page]), page
                stack.enter_context(patch.object(ops, "_open", opened))
                stack.enter_context(patch.object(ops.time, "time", return_value=1000))
                run = stack.enter_context(patch.object(ops.agent, "run", return_value="DONE"))
                visit = stack.enter_context(patch.object(ops, "_visit", return_value=({"12":candidate} if candidate else {}, {}, {})))
                if candidate == post:
                    self.assertEqual(ops.create_media(account, conn, path, "Caption"), "12_4242")
                else:
                    with self.assertRaises(meta.BrowserInterrupted) as caught:
                        ops.create_media(account, conn, path, "Caption")
                    self.assertNotIn("private", str(caught.exception))
                    self.assertTrue(caught.exception.uncertain)
                self.assertEqual(len(pages), 2)
                run.assert_called_once()
                visit.assert_called_once_with(pages[1], "https://www.instagram.com/browseracct/")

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

    def test_live_publishing_accepts_mp4_but_not_png(self):
        from relay.workflow import asset_issues
        base = {"status": "Approved", "rights_basis": "licensed", "rights_until": None, "disclosure_mode": "required",
                "disclosure": "#ad", "caption": "Caption", "width": 1080, "height": 1920}
        live = {"environment": "live", "options": {}}
        when = "2026-12-03T10:00:00+00:00"
        self.assertEqual(asset_issues(dict(base, media_type="video/mp4"), live, when), [])
        self.assertIn("JPEG or MP4", asset_issues(dict(base, media_type="image/png"), live, when)[0])
        self.assertIn("aspect ratio", asset_issues(dict(base, media_type="image/jpeg"), live, when)[0])
