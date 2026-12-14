"""Content Studio, Claude adapter, pasted tokens and token refresh.

Claude and Meta are mocked; nothing leaves the machine.
"""
import io
import os
import tempfile
import unittest
from collections import defaultdict, deque
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from cryptography.fernet import Fernet
from PIL import Image

from relay import app as server, db as store, media, meta, worker
from relay.studio import claude, content, tokens

REAL_ASK_JSON = claude.ask_json  # saved before setUp patches it
HEADERS = {"X-Relay-Action": "1"}
API = "/api/v1"
ACCOUNTS_YAML = """
model: claude-opus-5-5
accounts:
  - account_id: fitness_guru
    handle: ironpath_fit
    display_name: "Alex Rivera | Fitness"
    bio: "Strength coach."
    niche: fitness and wellness
    voice_description: "Motivational but grounded."
    target_audience: "Working professionals aged 28-45"
    preferred_content_types: [carousel, photo, reel]
    hashtag_groups:
      core: [fitnessjourney, strengthtraining]
    brand_keywords: [systems over motivation]
    instagram:
      label_ai_generated: true
      caption_disclosure: "Captions drafted with AI, reviewed by our team."
  - account_id: food_creative
    handle: plate_stories
    display_name: "Mia Chen | Food"
    niche: food storytelling
    voice_description: "Warm, nostalgic."
    target_audience: "Food enthusiasts"
    preferred_content_types: [photo]
"""

ARC = {"theme": "Rebuilding after a break", "description": "A comeback told honestly.",
       "key_messages": ["systems over motivation", "start smaller"], "story_beats": ["Week one", "Half the weight", "Three habits"]}
POST = {"caption": "Week one back. Half the weight, on purpose.", "hashtags": ["fitnessjourney", "#habitbuilding", "fitnessjourney"],
        "image_prompt": "A half-loaded barbell at dawn.", "alt_text": "A barbell with small plates.",
        "call_to_action": "Comment your one habit.", "carousel_slides": []}


def fake_claude(system, prompt, schema, **kwargs):
    if schema is content.ARC_SCHEMA:
        return dict(ARC)
    if schema is content.POST_SCHEMA:
        return dict(POST)
    return {"summary": "Plan looks consistent."}


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.key = Fernet.generate_key().decode()
        patches = [
            patch.object(server, "REQUESTS", defaultdict(deque)),
            patch.object(store, "DATA", root),
            patch.object(store, "MEDIA", root / "media"),
            patch.object(server, "MEDIA", root / "media"),
            patch("relay.seed.MEDIA", root / "media"),
            patch("relay.media.MEDIA", root / "media"),
            patch("relay.worker.MEDIA", root / "media"),
            patch.dict(os.environ, {"RELAY_ACCESS_PASSWORD": "test-pw", "RELAY_SESSION_KEY": "s" * 32,
                                    "RELAY_SECURE_COOKIE": "1", "RELAY_REQUIRE_AUTH": "",
                                    "ANTHROPIC_API_KEY": "", "ANTHROPIC_AUTH_TOKEN": "",
                                    "RELAY_CLAUDE_ENABLED": "1", "META_LIVE_ENABLED": "", "META_LOGIN_METHOD": "instagram",
                                    "META_TOKEN_KEY": self.key}),
            patch.object(claude, "ask_json", side_effect=fake_claude),
        ]
        for target in patches:
            target.start()
            self.addCleanup(target.stop)
        self.app = server.create_app()
        self.client = self.app.test_client()
        with self.client.session_transaction() as sess:
            sess["auth"] = True

    def get(self, path, code=200):
        resp = self.client.get(API + path)
        self.assertEqual(resp.status_code, code, resp.data[:550])
        return resp.json

    def send(self, method, path, data=None, code=200):
        resp = self.client.open(API + path, method=method, json=data or {}, headers=HEADERS)
        self.assertEqual(resp.status_code, code, resp.data[:550])
        return resp.json

    def post(self, path, data=None, code=200):
        return self.send("POST", path, data, code)

    def jpeg(self, size=(1080, 1350)):
        buf = io.BytesIO()
        Image.new("RGB", size, "#334455").save(buf, "JPEG")
        buf.seek(0)
        return buf

    def import_profiles(self):
        return self.post("/studio/profiles/import", {"yaml": ACCOUNTS_YAML})["imported"]

    def profile(self, handle):
        return next(p for p in self.get("/studio/profiles") if p["handle"] == handle)

    def draft_for(self, handle):
        pid = self.profile(handle)["id"]
        self.post(f"/studio/profiles/{pid}/next", code=202)
        content.run_next_task()
        return next(d for d in self.get("/studio/drafts") if d["handle"] == handle)

    def creative(self, did, **form):
        data = {"file": (self.jpeg(), "post.jpg"), "owned": "1", **form}
        return self.client.post(API + f"/studio/drafts/{did}/creative", data=data, headers=HEADERS)

    # ------------------------------------------------------------- profiles

    def test_import_profiles_is_idempotent_and_validated(self):
        first = self.import_profiles()
        self.assertEqual([r["handle"] for r in first], ["ironpath_fit", "plate_stories"])
        self.assertFalse(any(r["linked"] for r in first))
        again = self.import_profiles()
        self.assertTrue(all(r["updated"] for r in again))
        profiles = self.get("/studio/profiles")
        self.assertEqual(len(profiles), 2)
        fit = self.profile("ironpath_fit")
        self.assertEqual(fit["hashtag_groups"]["core"], ["fitnessjourney", "strengthtraining"])
        self.assertTrue(fit["ai_label"])
        self.post("/studio/profiles/import", {"yaml": "accounts: nope"}, 400)
        self.post("/studio/profiles/import", {"yaml": "accounts:\n  - handle: x"}, 400)

    # ------------------------------------------------------------- drafting

    def test_claude_drafts_arc_then_posts_in_supported_format(self):
        self.import_profiles()
        pid = self.profile("ironpath_fit")["id"]
        self.post(f"/studio/profiles/{pid}/next", code=202)
        self.post(f"/studio/profiles/{pid}/next", code=409)  # one task per account at a time
        content.run_next_task()
        draft = self.get("/studio/drafts")[0]
        self.assertEqual(draft["format"], "photo")  # carousel preferred, but the publisher posts photos today
        self.assertEqual(draft["beat"], "Week one")
        self.assertEqual(draft["hashtags"], ["fitnessjourney", "habitbuilding"])  # cleaned and de-duplicated
        arc = self.profile("ironpath_fit")["arc"]
        self.assertEqual((arc["posts_completed"], len(arc["beats"])), (1, 3))
        for _ in range(2):
            self.post(f"/studio/profiles/{pid}/next", code=202)
            content.run_next_task()
        self.assertIsNone(self.profile("ironpath_fit")["arc"])  # arc completed
        self.post(f"/studio/profiles/{pid}/next", code=202)
        content.run_next_task()
        self.assertEqual(self.profile("ironpath_fit")["arc"]["posts_completed"], 1)  # a fresh arc began

    def test_claude_unavailable_and_failures_are_reported(self):
        self.import_profiles()
        pid = self.profile("plate_stories")["id"]
        with patch.dict(os.environ, {"RELAY_CLAUDE_ENABLED": ""}):
            self.post(f"/studio/profiles/{pid}/next", code=409)
        self.post(f"/studio/profiles/{pid}/next", code=202)
        with patch.object(claude, "ask_json", side_effect=claude.ClaudeError("Claude declined this request.")):
            content.run_next_task()
        task = self.profile("plate_stories")["task"]
        self.assertEqual((task["status"], task["error"]), ("Failed", "Claude declined this request."))
        self.assertEqual(self.get("/studio/drafts"), [])

    def test_redraft_edit_and_reject(self):
        self.import_profiles()
        draft = self.draft_for("plate_stories")
        edited = self.send("PATCH", f"/studio/drafts/{draft['id']}", {"caption": "My edit", "hashtags": "one #two"})
        self.assertEqual((edited["caption"], edited["hashtags"]), ("My edit", ["one", "two"]))
        self.send("PATCH", f"/studio/drafts/{draft['id']}", {"hashtags": " ".join(f"t{i}" for i in range(31))}, 400)
        self.post(f"/studio/drafts/{draft['id']}/redraft", {"note": "shorter"}, 202)
        content.run_next_task()
        self.assertEqual(self.get(f"/studio/drafts/{draft['id']}")["caption"], POST["caption"])
        self.post(f"/studio/drafts/{draft['id']}/reject")
        self.assertEqual(self.get("/studio/drafts"), [])

    # ------------------------------------------------------ draft → publish

    def test_simulated_end_to_end_from_draft_to_verified_post(self):
        self.import_profiles()
        account = next(a for a in self.get("/accounts") if a["status"] == "Ready")
        pid = self.profile("ironpath_fit")["id"]
        self.send("PATCH", f"/studio/profiles/{pid}", {"account_id": account["id"]})
        draft = self.draft_for("ironpath_fit")

        self.assertEqual(self.creative(draft["id"], owned="0").status_code, 400)
        resp = self.creative(draft["id"], alt_text="Barbell at dawn")
        self.assertEqual(resp.status_code, 201, resp.data)
        draft = resp.json
        asset = self.get(f"/assets/{draft['asset_id']}")
        self.assertEqual((asset["status"], asset["rights_basis"], asset["disclosure_mode"]), ("Draft", "owned", "not_applicable"))
        self.assertEqual((asset["alt_text"], asset["ai_generated"]), ("Barbell at dawn", 1))
        self.assertTrue(asset["caption"].endswith("#fitnessjourney #habitbuilding\n\nCaptions drafted with AI, reviewed by our team."))
        self.assertEqual(self.creative(draft["id"]).status_code, 409)  # one creative per draft

        self.post(f"/studio/drafts/{draft['id']}/campaign", {}, 400)  # attestation required
        cid = self.post(f"/studio/drafts/{draft['id']}/campaign", {"confirm": True}, 201)["campaign_id"]
        cp = self.get(f"/campaigns/{cid}")
        self.assertEqual(cp["options"]["publication_type"], "unpaid_editorial")

        self.post(f"/campaigns/{cid}/generate-plan")
        worker.tick()
        self.assertTrue(self.get(f"/campaigns/{cid}")["run"]["output"]["blockers"])  # creative not approved yet
        self.post(f"/assets/{asset['id']}/approve")
        self.post(f"/campaigns/{cid}/generate-plan")
        worker.tick()
        plan = self.get(f"/campaigns/{cid}")["run"]["output"]
        self.assertEqual((plan["blockers"], plan["count"]), ([], 1))
        self.assertEqual(plan["model_advice"]["summary"], "Plan looks consistent.")  # Claude advice, advisory only
        self.post(f"/campaigns/{cid}/request-approval")
        self.post(f"/campaigns/{cid}/approve")
        self.post(f"/campaigns/{cid}/start")
        with store.db(True) as c:
            c.execute("UPDATE jobs SET due=? WHERE campaign_id=?", (store.stamp(-3), cid))
        worker.tick()
        self.assertEqual(self.get(f"/campaigns/{cid}")["jobs"][0]["state"], "Verified")
        self.assertEqual(self.get(f"/studio/drafts/{draft['id']}")["campaign_state"], "Completed")

    def test_password_connect_links_profile_and_publishes_with_ai_label(self):
        self.import_profiles()
        settings={"uuids":{"phone_id":"p","uuid":"u"},"cookies":{"sessionid":"sess"}}

        class FakeClient:
            def __init__(self):
                self._settings=dict(settings)
                self.user_id="178400"
            def login(self, username, password, verification_code=""):
                if password != "hunter2":
                    raise RuntimeError("bad password")
            def get_settings(self):
                return self._settings
            def set_settings(self, value):
                self._settings=dict(value)
            def user_info(self, pk):
                return type("Info", (), {"follower_count": 900})()

        with patch("instagrapi.Client", FakeClient):
            self.post("/integrations/instagram/password", {"username": "ironpath_fit", "password": "wrong"}, 409)
            account = self.post("/integrations/instagram/password", {"username": "ironpath_fit", "password": "hunter2"}, 201)["account"]
        self.assertEqual((account["handle"], account["status"]), ("ironpath_fit", "Ready"))
        self.assertEqual(self.profile("ironpath_fit")["account_id"], account["id"])  # auto-linked by handle
        with store.db() as c:
            row = store.one(c, "SELECT * FROM connections WHERE account_id=?", (account["id"],))
        self.assertNotIn(b"hunter2", row["token"])  # encrypted at rest
        self.assertNotIn(b"sess", row["session"])
        self.assertEqual(meta.credential(row), "hunter2")
        self.assertNotIn("hunter2", self.client.get(API + "/integrations").get_data(as_text=True))

        draft = self.draft_for("ironpath_fit")
        asset_id = self.creative(draft["id"], alt_text="Barbell at dawn").json["asset_id"]
        self.post(f"/assets/{asset_id}/approve")
        cid = self.post(f"/studio/drafts/{draft['id']}/campaign", {"confirm": True}, 201)["campaign_id"]
        with patch.dict(os.environ, {"META_LIVE_ENABLED": "1"}):
            self.post(f"/campaigns/{cid}/generate-plan")
            worker.tick()
            self.assertEqual(self.get(f"/campaigns/{cid}")["run"]["output"]["blockers"], [])
            self.post(f"/campaigns/{cid}/request-approval")
            self.post(f"/campaigns/{cid}/approve")
            self.post(f"/campaigns/{cid}/start", {"confirm": "PUBLISH LIVE"})
            with store.db(True) as c:
                c.execute("UPDATE jobs SET due=? WHERE campaign_id=?", (store.stamp(-3), cid))
            with patch.object(meta, "client", lambda account, connection: FakeClient()), \
                 patch.object(meta, "create_media", return_value="666") as create, \
                 patch.object(meta, "verify", return_value={}):
                worker.tick()
        kwargs = create.call_args.kwargs
        self.assertEqual((kwargs["alt_text"], kwargs["ai_generated"]), ("Barbell at dawn", True))
        self.assertEqual(create.call_args.args[0]["external_id"], "178400")
        job = self.get(f"/campaigns/{cid}")["jobs"][0]
        self.assertEqual((job["state"], job["external_id"]), ("Verified", "666"))

    def test_create_media_sends_alt_text_and_ai_label(self):
        class FakeClient:
            def __init__(self):
                self.user_id = "178400"
                self.calls = []
            def login(self, *a, **kw):
                pass
            def get_settings(self):
                return {}
            def set_settings(self, value):
                pass
            def photo_upload(self, path, caption, extra_data=None):
                self.calls.append({"path": path, "caption": caption, "extra_data": extra_data})
                return type("M", (), {"id": "123_456", "pk": 12345})()
        client = FakeClient()
        connection = {"token": meta.cipher().encrypt(b"pw"), "session": None, "account_id": "ig-1"}
        account = {"id": "ig-1", "handle": "ironpath_fit", "external_id": "178400", "environment": "live"}
        with patch.object(meta, "client", return_value=client):
            media_id = meta.create_media(account, connection, "/tmp/x.jpg", "hello", alt_text="alt text", ai_generated=True)
        self.assertEqual(media_id, "123_456")
        call = client.calls[0]
        self.assertEqual(call["extra_data"]["custom_accessibility_caption"], "alt text")
        self.assertEqual(call["extra_data"]["text_post_app_badge"], 1)
        with patch.object(meta, "client", return_value=client):
            meta.create_media(account, connection, "/tmp/x.jpg", "hello")
        self.assertIsNone(client.calls[1]["extra_data"])

        # ------------------------------------------------------------ session reuse

    def test_refresh_due_is_a_noop(self):
        self.assertEqual(tokens.refresh_due(), 0)

    def test_stored_session_is_reused_and_rotated_settings_are_saved(self):
        rotated = {"uuids": {"phone_id": "new"}, "cookies": {"sessionid": "rotated"}}

        class FakeClient:
            def __init__(self):
                self.user_id = "99"
                self._settings = {}
            def login(self, username, password, verification_code=""):
                return None
            def get_settings(self):
                return dict(rotated)
            def set_settings(self, value):
                self._settings = dict(value)

        with store.db(True) as c:
            c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,kind,external_id)
                         VALUES ('ig-1','live','acct','acct','x','x','x',0,0,0,'Ready','Professional','99')""")
            c.execute("INSERT INTO connections(account_id,token,scopes,expires,login_method) VALUES (?,?,?,?,?)",
                      ("ig-1", meta.cipher().encrypt(b"oldtoken"), '["instagram"]', "9999-12-31T23:59:59+00:00", "instagram"))
            account = store.one(c, "SELECT * FROM accounts WHERE id='ig-1'")
            connection = store.one(c, "SELECT * FROM connections WHERE account_id='ig-1'")
        client = FakeClient()
        with patch.object(meta, "Client", FakeClient, create=True):
            pass
        with patch("instagrapi.Client", FakeClient):
            loaded = meta.client(account, connection)
        self.assertEqual(loaded.user_id, "99")
        with store.db() as c:
            saved = store.one(c, "SELECT * FROM connections WHERE account_id='ig-1'")
        self.assertEqual(meta._stored_settings(saved)["cookies"]["sessionid"], "rotated")
        self.assertEqual(meta.credential(saved), "oldtoken")

        # -------------------------------------------------------------- adapter

    def test_claude_adapter_uses_structured_output_fallbacks_and_handles_refusal(self):
        reply = NS(stop_reason="end_turn", content=[NS(type="thinking"), NS(type="text", text='{"summary": "ok"}')])
        fake = NS(beta=NS(messages=NS(create=lambda **kw: (calls.append(kw), reply)[1])))
        calls = []
        with patch.object(claude, "client", return_value=fake):
            self.assertEqual(REAL_ASK_JSON("sys", "prompt", claude.ADVICE_SCHEMA), {"summary": "ok"})
            kw = calls[0]
            self.assertEqual(kw["model"], "claude-opus-5-5")
            self.assertEqual(kw["thinking"], {"type": "adaptive"})
            self.assertEqual(kw["fallbacks"], "default")
            self.assertEqual(kw["output_config"]["format"]["type"], "json_schema")
            reply.stop_reason = "refusal"
            with self.assertRaises(claude.ClaudeError):
                REAL_ASK_JSON("sys", "prompt", claude.ADVICE_SCHEMA)


if __name__ == "__main__":
    unittest.main()
