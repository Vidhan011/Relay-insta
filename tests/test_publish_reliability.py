"""Failure statuses, safe retries, timings and Claude request shape for publishing. No browser, no network."""
import contextlib
import os
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from relay import browser_runtime, db as store, meta, timing, worker
from relay.igbrowser import agent, ops, profile
from tests import test_relay, test_studio
from tests.test_igbrowser import BrowserConnectionTests, FakePage, reply, text, tool


def failing_open(error):
    @contextlib.contextmanager
    def opened(*args):
        raise error
        yield
    return opened


class SetupFailureTests(unittest.TestCase):
    """Anything that stops the browser from opening happens before Share."""

    def publish_with(self, error):
        with patch.object(ops, "_open", failing_open(error)), patch("os.path.isfile", return_value=True):
            with self.assertRaises(meta.ProviderError) as raised:
                ops.create_media({"handle": "me"}, {}, "/tmp/clip.mp4", "Caption")
        return raised.exception

    def test_temporary_setup_failures_are_retryable(self):
        for error in (meta.BrowserCapacity(), meta.ProviderError("Browser busy", transient=True),
                      meta.BrowserInterrupted(), ops.PlaywrightTimeout("slow")):
            with self.subTest(error=type(error).__name__):
                result = self.publish_with(error)
                self.assertIsInstance(result, meta.BeforePublish)
                self.assertEqual(result.stage, "browser_setup")
                self.assertTrue(result.transient)
                self.assertFalse(result.uncertain)

    def test_signed_out_profile_fails_without_retry(self):
        result = self.publish_with(meta.ProviderError(profile.REAUTH))
        self.assertIsInstance(result, meta.BeforePublish)
        self.assertFalse(result.transient)
        self.assertIn("signed this account out", str(result))

    def test_connection_failures_are_marked_temporary(self):
        for reason in ("boom", "429 too many requests"):
            pw = MagicMock()
            pw.__enter__.return_value.chromium.connect_over_cdp.side_effect = RuntimeError(reason)
            with self.subTest(reason=reason), patch.dict(os.environ, {"BROWSERLESS_TOKEN": "t"}), \
                    patch("playwright.sync_api.sync_playwright", return_value=pw):
                with self.assertRaises(meta.ProviderError) as raised:
                    with browser_runtime.persistent_context("profile"):
                        pass
                self.assertTrue(raised.exception.transient)


class WorkerRetryTests(unittest.TestCase):
    setUp = test_relay.RelayTests.setUp
    get = test_relay.RelayTests.get
    post = test_relay.RelayTests.post
    campaign = test_relay.RelayTests.campaign
    plan = test_relay.RelayTests.plan
    upload = test_relay.RelayTests.upload
    start_live_job = test_relay.RelayTests.start_live_job

    def tick_due(self):
        with store.db(True) as c:
            c.execute("UPDATE jobs SET due=? WHERE state='Retry scheduled'", (store.stamp(-10),))
        worker.tick()

    def job(self, cid):
        return self.get(f"/campaigns/{cid}")["jobs"][0]

    @contextlib.contextmanager
    def live(self, outcomes):
        with patch.dict(os.environ, {"META_LIVE_ENABLED": "1", "META_TOKEN_KEY": "test"}), \
                patch.object(meta, "configured", return_value=True), \
                patch.object(meta, "verify", return_value={}), \
                patch.object(meta, "create_media", side_effect=outcomes) as publish:
            yield self.start_live_job(), publish

    def busy(self):
        return meta.BeforePublish("Browser busy.", "browser_setup", transient=True)

    def test_temporary_setup_failure_is_retried_until_it_publishes(self):
        with self.live([self.busy(), "99_111"]) as (cid, publish):
            worker.tick()
            self.assertEqual(self.job(cid)["state"], "Retry scheduled")
            self.tick_due()
            self.assertEqual(self.job(cid)["state"], "Verified")
            self.assertEqual(publish.call_count, 2)

    def test_retries_stop_after_four_attempts_and_allow_manual_retry(self):
        with self.live([self.busy() for _ in range(6)]) as (cid, publish):
            worker.tick()
            for _ in range(5):
                self.tick_due()
            job = self.job(cid)
            self.assertEqual(job["state"], "Failed")
            self.assertEqual(publish.call_count, 4)
            self.assertTrue(self.get("/jobs/" + job["id"])["can_retry"])

    def test_attempt_records_step_timings(self):
        def publish(*args, **kwargs):
            with timing.span("agent"):
                timing.add("model_turns")
            return "99_111"
        with self.live(publish) as (cid, _):
            worker.tick()
            attempt = self.get("/jobs/" + self.job(cid)["id"])["attempts"][0]
        timings = attempt["diagnostics"]["timings"]
        self.assertEqual(timings["model_turns"], 1)
        self.assertGreaterEqual(timings["agent"], 0)
        self.assertGreaterEqual(timings["total"], timings["agent"])


class TimingTests(unittest.TestCase):
    def test_spans_accumulate_and_survive_errors(self):
        with timing.collect() as data:
            for _ in range(2):
                with self.assertRaises(ValueError), timing.span("step"):
                    raise ValueError
        self.assertEqual(list(data), ["step"])

    def test_spans_outside_a_collection_are_ignored(self):
        with timing.span("step"):
            timing.add("count")


class LineBreakTests(unittest.TestCase):
    """Web forms store CRLF; Claude can only type LF and Instagram returns LF."""
    setUp = test_studio.StudioTests.setUp
    CAPTION = "First line\r\n\r\nSecond line"
    PLAIN = "First line\n\nSecond line"

    def test_multiline_caption_can_be_typed_and_confirmed(self):
        _, account, conn = BrowserConnectionTests.connect(self)
        path = os.path.join(store.DATA, "clip.mp4")
        with open(path, "wb") as f:
            f.write(b"\0\0\0\x18ftypmp42")
        posted = {"id": "5_4242", "taken_at": int(time.time()), "user": {"pk": "4242"},
                  "caption": {"text": self.PLAIN}}
        with contextlib.ExitStack() as stack:
            for p in BrowserConnectionTests.fake_browser(self, {}):
                stack.enter_context(p)
            stack.enter_context(patch.object(ops, "_own_media", return_value=[posted]))
            run = stack.enter_context(patch.object(ops.agent, "run", return_value="DONE"))
            self.assertEqual(ops.create_media(account, conn, path, self.CAPTION, alt_text=self.CAPTION), "5_4242")
        self.assertEqual(run.call_args.kwargs["allowed_texts"], [self.PLAIN, self.PLAIN])
        self.assertNotIn("\r", run.call_args.kwargs["task"])

    def test_multiline_comment_is_approved_with_plain_line_breaks(self):
        _, account, conn = BrowserConnectionTests.connect(self)
        with contextlib.ExitStack() as stack:
            for p in BrowserConnectionTests.fake_browser(self, {}):
                stack.enter_context(p)
            stack.enter_context(patch.object(ops, "_find_own", return_value="7"))
            run = stack.enter_context(patch.object(ops.agent, "run", return_value="DONE"))
            ops.create_comment("5_4242", self.CAPTION, conn, account)
        self.assertEqual(run.call_args.kwargs["allowed_texts"], [self.PLAIN])


class ClaudeRequestTests(unittest.TestCase):
    def run_agent(self, responses, **kwargs):
        page = FakePage()
        client = MagicMock()
        sent = []

        def create(**request):
            sent.append(dict(request, messages=list(request["messages"])))
            response = responses[len(sent) - 1]
            if isinstance(response, Exception):
                raise response
            return response
        client.messages.create.side_effect = create
        with patch.object(agent.claude, "available", return_value=True), \
                patch.object(agent.claude, "client", return_value=client):
            agent.run(NS(pages=[page]), page, handle="me", task="t", allowed_texts=[], **kwargs)
        return sent

    def test_requests_are_cached_and_history_is_append_only(self):
        first, second = self.run_agent([reply(tool("screenshot", 1)), reply(text("DONE"), stop="end_turn")])
        self.assertEqual(first["cache_control"], {"type": "ephemeral"})
        self.assertEqual(second["messages"][:len(first["messages"])], first["messages"])

    def test_browser_steps_use_their_own_model(self):
        sent = self.run_agent([reply(text("DONE"), stop="end_turn")])
        self.assertEqual(sent[0]["model"], "anthropic/claude-haiku-5.5")
        self.assertNotEqual(agent.claude.BROWSER_MODEL, agent.claude.MODEL)

    def test_model_time_and_cache_use_are_recorded(self):
        done = reply(text("DONE"), stop="end_turn")
        done.usage = NS(input_tokens=10, cache_read_input_tokens=900)
        with timing.collect() as data:
            self.run_agent([done])
        self.assertEqual((data["model_turns"], data["input_tokens"], data["cache_read_tokens"]), (1, 10, 900))
        self.assertIn("model", data)

    def test_overloaded_model_before_any_action_is_retryable(self):
        import anthropic
        error = anthropic.APIConnectionError(request=MagicMock())
        with self.assertRaises(meta.BeforePublish) as raised:
            self.run_agent([error], upload="clip.mp4")
        self.assertTrue(raised.exception.transient)

    def test_publishing_uses_low_effort(self):
        with patch.object(ops.agent, "run", side_effect=meta.BeforePublish("Stopped", "image_crop")) as run:
            with self.assertRaises(meta.BeforePublish):
                ops._publish_once(None, FakeHarvestPage(), {"handle": "me"}, "/tmp/clip.mp4", "c", ["x"], [], 0)
        self.assertEqual(run.call_args.kwargs["effort"], "low")


class FakeHarvestPage(FakePage):
    def remove_listener(self, *args):
        pass


if __name__ == "__main__":
    unittest.main()
