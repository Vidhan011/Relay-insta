import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from relay import app as server, db as store, instagram_v2, intelligence

BASE="/api/v1/intelligence"
HEADERS={"X-Relay-Action":"1"}


class IntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.resources=ExitStack()
        self.addCleanup(self.resources.close)
        root=Path(self.resources.enter_context(tempfile.TemporaryDirectory()))
        for name,value in {
            "relay.db.DATA":root,"relay.db.MEDIA":root/"media","relay.seed.MEDIA":root/"media",
            "relay.app.MEDIA":root/"media","relay.intelligence.MEDIA":root/"media",
        }.items():
            self.resources.enter_context(patch(name,value))
        self.resources.enter_context(patch.dict(os.environ,{"RELAY_ACCESS_PASSWORD":"","META_LIVE_ENABLED":"0",
            "META_APP_ID":"","META_REDIRECT_URI":"","RELAY_INTEL_MODEL":"","RELAY_INTEL_VISION_MODEL":""}))
        self.client=server.create_app().test_client()

    def get(self,path):
        response=self.client.get(BASE+path)
        self.assertEqual(200,response.status_code,response.json)
        return response.json

    def post(self,path,data,status=200):
        response=self.client.post(BASE+path,json=data,headers=HEADERS)
        self.assertEqual(status,response.status_code,response.json)
        return response.json

    def lab(self,count=10,budget=100):
        return self.post("/experiments",{"name":"Watch editorial lab","count":count,"budget":budget},201)["id"]

    def publish(self,run,title,asset=None):
        run_data=self.get("/experiments/"+run)
        # A design editor publishes and the watch specialist decides whether to engage.
        author=next(m for m in run_data["members"] if m["category"]=="design")
        return self.post("/experiments/"+run+"/posts",{"agent_id":author["id"],"title":title,
            "caption":"This mechanical watch uses a manually wound movement and a matte dial. The case measures 38 mm.",
            "asset_id":asset or ""},201)

    def drain(self):
        with patch("relay.meta.graph",side_effect=AssertionError("Simulation attempted a provider call")):
            for _ in range(500):
                if not intelligence.tick():
                    return
        self.fail("Simulation exceeded bounded fixture execution")

    def test_watch_workflow_persists_and_retrieves_memory_after_restart(self):
        run=self.lab()
        snapshot=self.get("/experiments/"+run)
        self.assertEqual(10,len({agent["category"] for agent in snapshot["members"]}))
        with store.db() as c:
            asset=store.one(c,"SELECT id FROM assets WHERE media_type='image/jpeg' LIMIT 1")["id"]
        post=self.publish(run,"Mechanical watch editorial",asset)
        self.assertFalse(intelligence.tick())
        self.post("/experiments/"+run+"/control",{"action":"start"})
        self.drain()
        result=self.get("/experiments/"+run+"/export")
        analysis=result["posts"][0]["analysis"]
        self.assertEqual("deterministic",analysis["engine"])
        self.assertIn("watches",analysis["topics"])
        self.assertTrue(any(item["output"].get("kind")=="decline" for item in result["activity"]))
        thread=next(t for t in result["conversations"] if "movement" in t["messages"][0]["text"])
        self.assertGreaterEqual(len(thread["messages"]),3)
        self.assertTrue(result["relationships"])
        self.assertEqual([],self.get("/conversations?environment=live")["items"])
        # Rebuild the Flask app and open fresh SQLite connections.
        self.client=server.create_app().test_client()
        self.assertEqual(post["id"],self.get("/experiments/"+run)["posts"][0]["id"])
        self.assertEqual(result["memories"],self.get("/experiments/"+run+"/export")["memories"])
        follow_up=self.publish(run,"Mechanical watch follow-up")
        self.post("/experiments/"+run+"/control",{"action":"resume"})
        self.drain()
        follow_up_items=[item for item in self.get("/experiments/"+run+"/export")["activity"] if item["post_id"]==follow_up["id"]]
        self.assertTrue(any(item["output"].get("memory_refs") for item in follow_up_items))
        findings=self.get("/recommendations?topic=watches&run="+run)
        self.assertTrue(findings["sources"])
        self.assertTrue(findings["observations"])
        self.assertTrue(findings["hypothesis"])
        self.assertEqual([],self.get("/recommendations?topic=watches&environment=live")["observations"])
        graph=self.get("/experiments/"+run+"/graph")
        self.assertTrue({"agent","account","topic","publication","conversation","creative"}<={item["kind"] for item in graph["nodes"]})

    def test_250_agents_pause_and_budget_recovery(self):
        run=self.lab(250,250)
        self.publish(run,"Network watch review")
        self.post("/experiments/"+run+"/control",{"action":"start"})
        self.assertTrue(intelligence.tick())
        self.post("/system",{"paused":True})
        self.assertFalse(intelligence.tick())
        self.post("/system",{"paused":False})
        self.drain()
        limited=self.get("/experiments/"+run)
        self.assertEqual(250,len(limited["members"]))
        self.assertEqual(250,limited["used"])
        self.assertEqual("budget",limited["state"])
        self.assertEqual(0,limited["tokens"])
        self.post("/experiments/"+run+"/control",{"action":"extend","actions":200})
        self.post("/experiments/"+run+"/control",{"action":"resume"})
        self.drain()
        self.assertEqual("complete",self.get("/experiments/"+run)["state"])
        self.assertEqual(200,self.client.post("/api/v1/simulation/reset",headers=HEADERS,json={"confirm":"RESET SIMULATION"}).status_code)
        self.assertEqual([],self.get("/experiments")["items"])

    def test_provider_permissions_and_signed_inbox_reviews(self):
        with store.db(True) as c:
            c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,external_id)
                         VALUES ('live-test','live','test','Test','US','watches','English',0,0,0,'Ready','1001')""")
            c.execute("""INSERT INTO connections(account_id,token,scopes,expires,login_method)
                         VALUES ('live-test',X'01','["instagram_basic","instagram_content_publish"]',?,'unified')""",(store.stamp(3600),))
        self.post("/live-sync",{"account_id":"live-test"},409)
        capabilities=self.get("/performance?environment=live")["accounts"][0]["capabilities"]
        self.assertIn("manage_comments",capabilities["comments"])
        self.assertIn("manage_insights",capabilities["insights"])
        with store.db(True) as c:
            c.execute("""UPDATE connections SET scopes='["instagram_basic","instagram_manage_comments","instagram_manage_insights"]'
                         WHERE account_id='live-test'""")
        self.post("/live-sync",{"account_id":"live-test"},202)
        with patch.object(instagram_v2,"collect",return_value=([
            ("media","202","FEED","reach",40,"reported",None),("media","202","FEED","likes",4,"reported",None)
        ],[("comment","1234","reader","reader","Is it a hand-wound movement?",store.stamp())])):
            instagram_v2.tick()
        perf=self.get("/performance?environment=live")
        self.assertEqual(.1,perf["items"][0]["ratios"]["likes_per_reach"])
        inbox=self.get("/conversations?environment=live")["items"]
        tid=inbox[0]["id"]
        mid=self.post("/conversations/"+tid+"/draft",{"text":"Yes, the documented movement is hand-wound."},201)["id"]
        path="/conversations/"+tid+"/reply/"+mid
        with patch.object(instagram_v2.meta,"graph") as graph:
            self.post(path,{"action":"approve-and-send"},403)
            graph.assert_not_called()
        with patch.dict(os.environ,{"RELAY_INTEL_LIVE_REPLIES":"1"}),patch.object(instagram_v2.meta,"credential",return_value="local-test"),patch.object(instagram_v2.meta,"graph",return_value={"id":"5678"}) as graph:
            self.assertEqual("sent",self.post(path,{"action":"approve-and-send"})["state"])
            self.post(path,{"action":"approve-and-send"},409)
            graph.assert_called_once()
        self.assertEqual([],self.get("/conversations?environment=simulation")["items"])

    def test_configured_vision_receives_pixels_and_records_model_usage(self):
        from relay.intelligence_models import analyse
        from relay import intelligence_models
        with store.db() as c:
            asset=store.one(c,"SELECT * FROM assets WHERE media_type='image/jpeg' LIMIT 1")
        with patch.dict(os.environ,{"RELAY_INTEL_VISION_MODEL":"fixture-vision","RELAY_INTEL_URL":"http://127.0.0.1:1/v1"}), \
             patch.object(intelligence_models,"call_model",return_value=(
                 {"subject":"Watch face","topics":["watches"],"objects":["watch","dial"],"visual_observations":["A circular dial"],"claims":["The caption says it uses a hand-wound movement."]},
                 {"engine":"llm","model":"fixture-vision","tokens":720,"usd":"0.001"}
             )) as model:
            result=analyse({"title":"Watch","caption":"The watch has a hand-wound movement."},asset,
                           intelligence.MEDIA/asset["file"],True)
        self.assertTrue(model.call_args.args[2][1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(("analysed","llm",720),(result["visual_status"],result["engine"],result["tokens"]))

    def test_reel_validation_probes_real_video_encoding(self):
        import shutil
        import subprocess
        from relay import media
        ffmpeg=shutil.which("ffmpeg")
        if not ffmpeg or not shutil.which("ffprobe"):
            self.skipTest("FFmpeg is required for the video fixture")
        video=intelligence.MEDIA/"valid.mp4"
        subprocess.run([ffmpeg,"-nostdin","-loglevel","error","-f","lavfi","-i","color=blue:s=360x640:r=25",
                        "-t","3.2","-c:v","libx264","-pix_fmt","yuv420p",str(video)],check=True,timeout=12)
        invalid=intelligence.MEDIA/"invalid.mp4"
        invalid.write_bytes(b"not an mp4")
        with patch.object(media,"MEDIA",intelligence.MEDIA):
            self.assertEqual(video.read_bytes(),media.instagram_reel({"file":video.name}))
            with self.assertRaisesRegex(Exception,"could not be inspected"):
                media.instagram_reel({"file":invalid.name})

    def test_activity_records_model_decision_without_supplying_fallback_copy(self):
        from relay import intelligence_models
        from relay.db import dump
        run=self.post("/experiments",{"name":"Telemetry","count":5,"budget":40,"token_budget":30000,
                                     "max_turns":0},201)["id"]
        self.publish(run,"Model decision")
        self.post("/experiments/"+run+"/control",{"action":"start"})
        with patch.dict(os.environ,{"RELAY_INTEL_MODEL":"fixture-text","RELAY_INTEL_URL":"http://127.0.0.1:11434/v1"}), \
             patch.object(intelligence_models.httpx,"post") as transport:
            def model_reply(endpoint,**request):
                from unittest.mock import Mock
                response=Mock(is_error=False)
                prompt=request["json"]["messages"]
                if "Analyse the editorial text" in prompt[0]["content"]:
                    output={"subject":"Mechanical watch","topics":["watches"],"claims":["38 mm case"],"theme":"watches"}
                else:
                    self.assertNotIn('"draft"',prompt[1]["content"])
                    output={"kind":"decline","text":"","reason":"The post needs a measurement source."}
                response.json.return_value={"model":"fixture-text-actual","id":"response-123",
                    "usage":{"prompt_tokens":320,"completion_tokens":45,"total_tokens":365},
                    "choices":[{"message":{"content":dump(output)}}]}
                return response
            transport.side_effect=model_reply
            self.drain()
        items=self.get("/activity?run="+run)["items"]
        self.assertEqual(5,len(items))
        for item in items:
            output=item["output"]
            self.assertEqual("llm",output["engine"])
            self.assertEqual("fixture-text-actual",output["model"])
            self.assertEqual(365,output["tokens"])
            self.assertEqual("response-123",output["provider_response_id"])
            self.assertGreaterEqual(output["execution_duration_ms"],output["model_duration_ms"])
            if item["phase"]=="discover":
                self.assertEqual(("decline","The post needs a measurement source."),(output["kind"],output["reason"]))

    def test_invalid_response_is_labelled_fallback_and_accounts_for_usage(self):
        from relay import intelligence_models
        run=self.post("/experiments",{"name":"Invalid output","count":5,"budget":20,"token_budget":20000},201)["id"]
        self.publish(run,"Fallback decision")
        self.post("/experiments/"+run+"/control",{"action":"start"})
        with patch.dict(os.environ,{"RELAY_INTEL_MODEL":"fixture-text","RELAY_INTEL_URL":"http://127.0.0.1:11434/v1"}), \
             patch.object(intelligence_models.httpx,"post") as transport:
            transport.return_value.is_error=False
            transport.return_value.json.return_value={"model":"fixture-text",
                "usage":{"prompt_tokens":10,"completion_tokens":2},
                "choices":[{"message":{"content":"malformed"}}]}
            self.assertTrue(intelligence.tick())
        record=next(item["output"] for item in self.get("/activity?run="+run)["items"] if item["phase"]=="analyse")
        self.assertEqual("deterministic",record["engine"])
        self.assertEqual(12,record["tokens"])
        self.assertEqual("fixture-text",record["model_attempt"]["model"])
        self.assertEqual(12,self.get("/experiments/"+run)["tokens"])

    def test_codex_provider_failure_does_not_emit_rules_as_an_agent_run(self):
        from relay import intelligence_models
        with patch.dict(os.environ,{"RELAY_INTEL_RUNTIME":"codex"}):
            run=self.post("/experiments",{"name":"Unavailable Codex","count":5,"budget":20,"token_budget":80000},201)["id"]
        self.publish(run,"Watch caption")
        self.post("/experiments/"+run+"/control",{"action":"start"})
        with patch.dict(os.environ,{"RELAY_INTEL_RUNTIME":"codex"}), \
             patch.object(intelligence_models,"configured",return_value="fixture-codex"), \
             patch.object(intelligence_models,"call_model",side_effect=intelligence_models.ModelFailure(
                 "Test provider unavailable",{"requested_model":"fixture-codex","tokens":None,"budget_tokens":0})):
            self.assertTrue(intelligence.tick())
        items=self.get("/activity?run="+run)["items"]
        self.assertEqual(1,len(items))
        self.assertEqual(("failed","failed"),(items[0]["state"],items[0]["output"]["engine"]))
        self.assertEqual("Test provider unavailable",items[0]["output"]["error"])
