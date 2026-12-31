import io
import os
import tempfile
import unittest
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from cryptography.fernet import Fernet

from relay import app as server, db as store, media, meta, worker
from relay.workflow import Rejected

HEADERS={"X-Relay-Action":"1"}
API="/api/v1"

class RelayTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name)
        patches=[
            patch.object(server,"REQUESTS",defaultdict(deque)),
            patch.object(store,"DATA",root),
            patch.object(store,"MEDIA",root/"media"),
            patch.object(server,"MEDIA",root/"media"),
            patch("relay.seed.MEDIA",root/"media"),
            patch("relay.media.MEDIA",root/"media"),
            patch("relay.worker.MEDIA",root/"media"),
            patch.dict(os.environ,{"BROWSERLESS_TOKEN":"","RELAY_SEED_DEMO":"1","RELAY_ACCESS_PASSWORD":"","OP_API_KEY":"","ANTHROPIC_AUTH_TOKEN":"","RELAY_CLAUDE_ENABLED":"","META_LIVE_ENABLED":"","META_TOKEN_KEY":"","RELAY_SESSION_KEY":"","RELAY_SECURE_COOKIE":"","RELAY_REQUIRE_AUTH":""}),
        ]
        for target in patches:
            target.start()
            self.addCleanup(target.stop)
        self.app=server.create_app()
        self.client=self.app.test_client()

    def get(self,path,code=200):
        resp=self.client.get(API+path)
        self.assertEqual(resp.status_code,code,resp.data[:550])
        return resp.json

    def post(self,path,data=None,code=200):
        resp=self.client.post(API+path,json=data or {},headers=HEADERS)
        self.assertEqual(resp.status_code,code,resp.data[:550])
        return resp.json

    def upload(self,brand=None,disclosure="#ad",content=None,rights_basis="unspecified"):
        file=io.BytesIO()
        if content:
            file.write(content)
        else:
            Image.new("RGB",(640,480),"#451725").save(file,"JPEG")
        file.seek(0)
        r=self.client.post(API+"/assets/upload",data={"file":(file,"key-visual.jpg"),"name":"Key visual","brand_id":brand or "","disclosure":disclosure,"rights_basis":rights_basis},headers=HEADERS)
        return r

    def campaign(self,approved=True,budget=15000000,environment="simulation",accounts=None):
        brand=self.post("/brands",{"name":"Chronograph Test"},201)
        upload=self.upload(brand["id"],rights_basis="owned" if environment=="live" else "unspecified")
        self.assertEqual(upload.status_code,201,upload.data)
        asset=upload.json
        if approved:
            self.post(f"/assets/{asset['id']}/approve")
        if accounts is None:
            accounts=[r["id"] for r in self.get("/accounts") if r["status"]=="Ready"][:3]
        campaign=self.post("/campaigns",{
            "brand_id":brand["id"],"name":"Chronograph launch","objective":"Product launch","brief":"Introduce a new watch.",
            "environment":environment,"budget":budget,"account_ids":accounts,"asset_ids":[asset["id"]],
            "audience":{"markets":["Mumbai"]},"options":{"required_disclosure":"#ad","rights_confirmed":True}
        },201)
        return campaign["id"]

    def plan(self,cid,approve=True):
        self.post(f"/campaigns/{cid}/generate-plan")
        self.assertEqual(self.get(f"/campaigns/{cid}")["state"],"Planning")
        worker.tick()
        plan=self.get(f"/campaigns/{cid}")
        self.assertEqual(len(plan["run"]["steps"]),8)
        if approve:
            self.post(f"/campaigns/{cid}/request-approval")
            self.post(f"/campaigns/{cid}/approve")
        return plan

    def make_due(self,cid):
        with store.db(True) as c:
            c.execute("UPDATE jobs SET due=? WHERE campaign_id=? AND state IN ('Queued','Retry scheduled')",(store.stamp(-3),cid))

    def test_end_to_end_with_retry_and_restart(self):
        self.assertEqual(len(self.get("/accounts")),250)
        self.assertEqual(len(self.get("/accounts?environment=live")),0)
        cid=self.campaign()
        self.post(f"/campaigns/{cid}/start",code=409)
        planned=self.plan(cid)
        self.assertEqual(len(planned["assignments"]),3)
        self.assertGreater(planned["run"]["output"]["committed"],0)
        self.post("/simulation/failures",{"count":1})
        self.post(f"/campaigns/{cid}/start")
        self.post(f"/campaigns/{cid}/start",code=409)
        self.make_due(cid)
        worker.tick()
        snapshot=self.get(f"/campaigns/{cid}")
        self.assertTrue(any(r["state"]=="Retry scheduled" for r in snapshot["jobs"]))
        self.app=server.create_app()
        self.client=self.app.test_client()
        self.make_due(cid)
        for _ in range(3):
            worker.tick()
        complete=self.get(f"/campaigns/{cid}")
        self.assertEqual(complete["state"],"Completed")
        self.assertEqual(len(complete["jobs"]),3)
        self.assertEqual(sorted(j["attempt"] for j in complete["jobs"]),[1,1,2])
        self.assertTrue(all(j["external_id"].startswith("sim-media-") for j in complete["jobs"]))
        self.assertGreater(self.get(f"/analytics/campaigns/{cid}")["metrics"]["impressions"],0)
        csv=self.client.get(f"{API}/analytics/campaigns/{cid}/export?format=csv")
        html=self.client.get(f"{API}/analytics/campaigns/{cid}/export")
        self.assertIn(b"sim-media-",csv.data)
        self.assertIn(b"SIMULATION DATA",html.data)
        self.assertIn(b"Chronograph launch",html.data)
        self.assertEqual(len(self.get("/campaigns?environment=live")),0)

    def test_creative_approval_and_upload_validation(self):
        cid=self.campaign(approved=False)
        self.assertIn("Review and approve this creative",self.plan(cid,False)["run"]["output"]["blockers"][0])
        self.post(f"/campaigns/{cid}/request-approval",code=409)
        self.assertEqual(self.upload(content=b"<html>invalid</html>").status_code,400)
        draft=self.upload(disclosure="").json
        self.post(f"/assets/{draft['id']}/approve",code=409)
        new=self.post(f"/assets/{draft['id']}/transform",{"aspect":"9:16"},201)
        self.assertEqual((new["width"],new["height"],new["status"]),(1080,1920,"Draft"))

    def test_auto_fit_upload_keeps_corners_and_original(self):
        for size, target, pad, corners in [
            ((180, 320), (1080, 1350), (20, 500), [(176, 12), (904, 1338)]),
            ((600, 100), (1080, 566), (300, 12), [(8, 201), (1072, 365)]),
        ]:
            with self.subTest(size=size):
                im = Image.new("RGB", size, (20, 42, 82))
                im.paste((240, 5, 5), (0, 0, 12, 12))
                im.paste((240, 5, 5), (size[0]-12, size[1]-12, *size))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=98)
                item = self.upload(content=buf.getvalue(), rights_basis="owned").json
                self.assertEqual((item["width"], item["height"]), target)
                self.assertEqual((item["status"], item["rights_basis"]), ("Draft", "owned"))
                original = self.get("/assets/"+item["version_of"])
                self.assertEqual((store.MEDIA/original["file"]).read_bytes(), buf.getvalue())
                with Image.open(store.MEDIA/item["file"]) as result:
                    self.assertEqual(result.size, target)
                    self.assertLess(max(abs(a-b) for a,b in zip(result.getpixel(pad), (20,42,82))), 5)
                    for pos in corners:
                        self.assertGreater(result.getpixel(pos)[0], 215)
                self.post("/assets/"+item["id"]+"/approve")
                self.assertEqual(self.get("/assets/"+original["id"])["status"], "Draft")

    def test_feed_ready_jpeg_unchanged_and_manual_fit_preserves_metadata(self):
        buf = io.BytesIO()
        Image.new("RGB", (180, 120), "navy").save(buf, "JPEG")
        item = self.upload(content=buf.getvalue()).json
        self.assertIsNone(item["version_of"])
        self.assertEqual((store.MEDIA/item["file"]).read_bytes(), buf.getvalue())
        with store.db(True) as c:
            c.execute("UPDATE assets SET alt_text='Poster', ai_generated=1 WHERE id=?", (item["id"],))
        portrait = self.post("/assets/"+item["id"]+"/transform", {"aspect":"9:16"}, 201)
        fitted = self.post("/assets/"+portrait["id"]+"/transform", {"aspect":"auto"}, 201)
        self.assertEqual((fitted["width"], fitted["height"]), (1080, 1350))
        self.assertEqual((fitted["alt_text"], fitted["ai_generated"]), ("Poster", 1))

    def test_transparent_upload_and_exif_rotation(self):
        for kind in ("PNG", "WEBP"):
            buf = io.BytesIO()
            im = Image.new("RGBA", (120, 120), (0,0,0,0))
            im.paste("red", (30,30,90,90))
            im.save(buf, kind)
            item = self.upload(content=buf.getvalue()).json
            self.assertEqual(item["media_type"], "image/jpeg")
            with Image.open(store.MEDIA/item["file"]) as result:
                self.assertEqual(result.size, (120,120))
                self.assertGreater(min(result.getpixel((4,4))), 248)
                self.assertLess(result.getpixel((60,60))[1], 10)
        buf = io.BytesIO()
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (320,180), "orange").save(buf, "JPEG", exif=exif)
        rotated = self.upload(content=buf.getvalue()).json
        self.assertEqual((rotated["width"], rotated["height"]), (1080,1350))

    def test_writer_branch_uses_caption_and_requires_review(self):
        cid = self.campaign()
        path = "/campaigns/" + cid
        cp = self.get(path)
        data = {"action": "generate", "kind": "post", "account_id": cp["account_ids"][0],
                "followup": True, "delay": 20, "due": store.stamp(3600), "approved": True,
                "post_writer": {"mode": "template", "instructions": "{campaign} by {brand}"},
                "comment_writer": {"mode": "template", "instructions": "Follow-up to {post}"}}
        with patch("relay.studio.claude.ask_json") as provider:
            self.post(path + "/story", data)
            provider.assert_not_called()
        board = self.get(path)["story"]
        post, comment = board["posts"][0], board["comments"][0]
        self.assertEqual(post["caption"], cp["name"] + " by " + cp["brand"])
        self.assertEqual(comment["post_id"], post["id"])
        self.assertEqual(comment["message"], "Follow-up to " + post["caption"])
        self.assertEqual(datetime.fromisoformat(comment["due"]) - datetime.fromisoformat(post["due"]),
                         timedelta(minutes=20))
        self.assertFalse(comment["approved"])
        self.assertEqual(len(board["agents"]), 2)
        self.assertFalse(self.get(path)["jobs"])

    def test_writer_failure_never_saves_partial_branch(self):
        from relay.studio import claude
        cid = self.campaign()
        path = "/campaigns/" + cid
        account = self.get(path)["account_ids"][0]
        payload = {"action": "generate", "kind": "post", "account_id": account,
                   "post_writer": {"instructions": "Write a caption."}, "followup": True,
                   "comment_writer": {"instructions": "Ask a question."}}
        with patch.object(claude, "available", return_value=True), \
             patch.object(claude, "ask_json", side_effect=[{"text": "New caption"}, claude.ClaudeError()]) as ask:
            self.post(path + "/story", payload, 502)
            self.assertIn("New caption", ask.call_args.args[1])
        board = self.get(path)["story"]
        for key in ("posts", "comments", "agents"):
            self.assertFalse(board[key])

    def test_simulate_branch_scopes_delivery_and_respects_pause(self):
        cid = self.campaign()
        path = "/campaigns/" + cid
        self.plan(cid)
        self.post(path + "/schedule")
        jobs = self.get(path)["jobs"]
        for i, job in enumerate(jobs):
            self.post(path + "/story", {"kind": "comment", "job_id": job["id"],
                                       "due": store.stamp(7200), "approved": i != 2, "text": "Hello"})
        first = {"job_id": jobs[0]["id"]}
        self.post("/campaigns/RLY-241/simulate-branch", first, 409)
        self.post(path + "/pause")
        self.post(path + "/simulate-branch", first, 409)
        self.post(path + "/resume")
        self.post(path + "/simulate-branch", first)
        snapshot = self.get(path)
        self.assertEqual([j["id"] for j in snapshot["jobs"] if j["state"] == "Queued"], [first["job_id"]])
        self.assertEqual([c["job_id"] for c in snapshot["story"]["comments"] if c["due"] <= store.stamp()],
                         [first["job_id"]])
        self.post(path + "/simulate-branch", {"job_id": jobs[2]["id"]})
        self.assertEqual([c["job_id"] for c in self.get(path)["story"]["comments"] if c["due"] <= store.stamp()],
                         [first["job_id"]])

    def test_storyboard_repeat_account_and_verified_comment_delivery(self):
        from relay.studio import engagement
        cid = self.campaign(accounts=[])
        path = "/campaigns/" + cid
        cp = self.get(path)
        asset = cp["assets"][0]
        account = next(a for a in self.get("/accounts") if a["status"] == "Ready")
        story = path + "/story"
        cards = []
        for i in (1, 2):
            card = self.post(story, {"kind": "post", "account_id": account["id"], "asset_id": asset["id"],
                                     "text": f"Post {i}", "due": store.stamp(3600 * i)})
            cards.append(card["id"])
        drafts = self.get(path)["story"]["posts"]
        def summary():
            return next(c for c in self.get("/campaigns") if c["id"] == cid)

        draft_info = summary()
        self.assertEqual((draft_info["account_count"], draft_info["story_count"]), (1, 2))
        self.assertEqual(draft_info["proposed"], 0)
        self.assertIsNone(draft_info["next_due"])
        for draft in drafts:
            self.post("/assets/" + draft["asset_id"] + "/approve")
        self.post(story, {"kind": "comment", "post_id": cards[1], "text": "More details",
                          "due": store.stamp(8000), "approved": True})
        result = self.plan(cid)
        self.assertEqual([a["account_id"] for a in result["assignments"]], [account["id"]] * 2)
        self.assertEqual(summary()["proposed"], 2)
        self.post(path + "/start")
        jobs = self.get(path)["jobs"]
        self.assertEqual(summary()["next_due"], min(j["due"] for j in jobs))
        self.assertEqual(sorted(j["due"] for j in jobs), sorted(p["due"] for p in drafts))
        with store.db(True) as c:
            c.execute("UPDATE story_comments SET due=?", (store.stamp(-5),))
        self.assertFalse(engagement.send_next())
        for index in (0, 1):
            with store.db(True) as c:
                c.execute("UPDATE jobs SET due=? WHERE assignment_id=?",
                          (store.stamp(-10), result["assignments"][index]["id"]))
            worker.tick()
            self.assertEqual(engagement.send_next(), index == 1)
        self.assertFalse(engagement.send_next())
        self.assertIsNone(summary()["next_due"])
        comments = self.get(path)["story"]["comments"]
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["status"], "Sent")
        self.post("/simulation/reset", {"confirm": "RESET SIMULATION"})

    def test_story_comment_as_another_account_waits_for_verified_post(self):
        from relay.studio import engagement
        pub, author = [a for a in self.get("/accounts") if a["status"] == "Ready"][:2]
        cid = self.campaign(accounts=[])
        path = "/campaigns/" + cid
        story = path + "/story"
        asset = self.get(path)["assets"][0]
        post = self.post(story, {"kind": "post", "account_id": pub["id"], "asset_id": asset["id"],
                                 "text": "New release", "due": store.stamp(3600)})
        self.post("/assets/" + self.get(path)["story"]["posts"][0]["asset_id"] + "/approve")
        card = {"kind": "comment", "post_id": post["id"], "text": "Campaign team follow-up",
                "due": store.stamp(3800), "approved": True}
        with store.db(True) as c:
            c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status)
                         VALUES ('another-live','live','different','Example','IN','Test','English',0,0,0,'Ready')""")
        self.post(story, dict(card, commenter_id="another-live"), 400)
        self.post(story, dict(card, commenter_id=author["id"], action="generate"), 400)
        self.post(story, dict(card, commenter_id=author["id"]))
        self.assertEqual(self.get(path)["story"]["comments"][0]["commenter_handle"], author["handle"])
        self.plan(cid)
        self.post(path + "/schedule")
        job = self.get(path)["jobs"][0]
        self.post(path + "/simulate-branch", {"job_id": job["id"]})
        self.assertFalse(engagement.send_next())
        worker.tick()
        self.assertTrue(engagement.send_next())
        self.assertFalse(engagement.send_next())
        item = self.get(path)["story"]["comments"][0]
        self.assertEqual(item["status"], "Sent")
        with store.db() as c:
            row = store.one(c, """SELECT i.account_id,p.media_id,p.owned FROM engagement_items i
                                 JOIN engagement_posts p ON p.id=i.post_id WHERE i.id=?""", (item["item_id"],))
        self.assertEqual(row, {"account_id": author["id"], "owned": 0,
                               "media_id": self.get(path)["jobs"][0]["external_id"]})

    def test_story_agents_and_cross_campaign_boundaries(self):
        cid = self.campaign()
        path = "/campaigns/" + cid
        story = path + "/story"
        account = self.get(path)["account_ids"][0]
        with patch("relay.studio.claude.available", return_value=True), \
             patch("relay.studio.claude.ask_json", return_value={"text": "Review me"}):
            for kind in ("post", "comment"):
                self.post(story, {"kind": kind, "action": "configure", "instructions": "Use a friendly voice."})
            card = self.post(story, {"kind": "post", "action": "generate", "account_id": account})
            payload = {"kind": "comment", "action": "generate", "post_id": card["id"], "approved": True}
            self.post(story, payload)
        board = self.get(path)["story"]
        self.assertEqual(board["posts"][0]["caption"], "Review me")
        self.assertEqual(board["comments"][0]["approved"], 0)
        self.post("/campaigns/RLY-241/story", {"kind": "comment", "post_id": card["id"], "text": "Wrong"}, 409)
        self.assertEqual(self.plan(cid, False)["run"]["status"], "Blocked")
        self.post(story, {"kind": "post", "id": card["id"], "action": "delete"})
        self.assertEqual(self.get(path)["story"]["comments"], [])

    def test_plan_version_controls_approval_and_execution(self):
        cid = self.campaign()
        path = "/campaigns/" + cid
        first = self.plan(cid, False)
        self.assertEqual(first["workflow"]["actions"][0], "request-approval")
        self.post(path + "/request-approval")
        second = self.plan(cid, False)
        self.assertEqual(second["approvals"][0]["status"], "Superseded")
        stale = {"run_id": first["run"]["id"]}
        current = {"run_id": second["run"]["id"]}
        self.post(path + "/request-approval", current)
        self.post(path + "/approve", stale, 409)
        self.assertEqual(self.get(path)["workflow"]["actions"][0], "approve")
        self.post(path + "/approve", current)
        self.post(path + "/start", stale, 409)
        self.assertEqual(self.get(path)["jobs"], [])
        self.post(path + "/start", current)
        self.assertEqual(len(self.get(path)["jobs"]), 3)

    def test_plan_decisions_reconcile_with_distribution_and_cost(self):
        cid = self.campaign()
        result = self.plan(cid, False)
        run = result["run"]
        decisions = {s["agent"]: s["output"] for s in run["steps"]}
        records = result["assignments"]
        self.assertEqual([d["handle"] for d in decisions["Distribution"]["assignments"]],
                         [a["handle"] for a in records])
        self.assertEqual(sum(a["fee"] for a in records), run["output"]["committed"])
        with store.db(True) as c:
            c.execute("UPDATE assignments SET fee=fee+1 WHERE run_id=?", (run["id"],))
        self.post(f"/campaigns/{cid}/request-approval", code=409)

    def test_blockers_and_superseded_plan_are_consistent_across_views(self):
        cid = self.campaign(budget=100)
        path = "/campaigns/" + cid
        result = self.plan(cid, False)
        self.assertNotIn("request-approval", result["workflow"]["actions"])
        self.assertTrue(result["run"]["output"]["blockers"])
        self.assertEqual(self.client.patch(API + path, json={"budget": 15000000},
                                           headers=HEADERS).status_code, 200)
        self.plan(cid, False)
        self.assertTrue(self.get(path)["assignments"])
        self.assertEqual(self.client.patch(API + path, json={"brief": "Updated brief"},
                                           headers=HEADERS).status_code, 200)
        draft = self.get(path)
        self.assertEqual(draft["assignments"], [])
        self.assertTrue(draft["workflow"]["guidance"])

    def test_budget_and_permission_blockers(self):
        cid=self.campaign(budget=100)
        self.assertIn("budget",self.plan(cid,False)["run"]["output"]["blockers"][0])
        self.post(f"/campaigns/{cid}/approve",code=409)

    def test_expired_simulated_account_is_ineligible(self):
        account=next(r["id"] for r in self.get("/accounts") if r["status"]=="Expired")
        cid=self.campaign(accounts=[account])
        plan=self.plan(cid,False)
        self.assertEqual(plan["run"]["output"]["count"],0)
        self.assertEqual(plan["run"]["steps"][2]["output"]["exclusions"][0]["reason"],"Expired")

    def test_bulk_delete_campaigns_and_all_jobs(self):
        first = self.campaign()
        self.plan(first)
        self.post(f"/campaigns/{first}/start")
        with store.db(True) as c:
            c.execute("UPDATE jobs SET due=? WHERE campaign_id=?", (store.stamp(-5),first))
        worker.tick()
        self.post(f"/campaigns/{first}/pause")
        saved = self.get("/campaigns/"+first)
        second = self.post(f"/campaigns/{first}/duplicate",{},201)["id"]
        keep = self.post(f"/campaigns/{first}/duplicate",{},201)["id"]
        self.plan(keep)
        self.post(f"/campaigns/{keep}/start")
        payload = {"environment":"simulation","ids":[first,second],"job_count":3,"confirm":"DELETE"}
        self.post("/campaigns/delete",dict(payload,confirm=""),400)
        self.post("/campaigns/delete",dict(payload,environment="live"),409)
        self.post("/campaigns/delete",dict(payload,job_count=0),409)
        result = self.post("/campaigns/delete",payload)
        self.assertEqual(result, {"deleted":2,"jobs":3})
        for cid in (first,second):
            self.get("/campaigns/"+cid,404)
        self.assertEqual(len(self.get("/campaigns/"+keep)["jobs"]),3)
        self.assertEqual(len(self.get("/jobs?campaign="+first)),0)
        self.get("/assets/"+saved["assets"][0]["id"])
        self.assertEqual(len(self.get("/accounts")),250)
        with store.db() as c:
            self.assertFalse(c.execute("PRAGMA foreign_key_check").fetchall())
            for table in ("attempts","metrics"):
                self.assertEqual(sum(c.execute("SELECT count(*) FROM "+table+" WHERE job_id=?", (job["id"],)).fetchone()[0] for job in saved["jobs"]),0)

    def test_cancel_all_53_scheduled_jobs_across_pages(self):
        accounts = [a["id"] for a in self.get("/accounts") if a["status"] == "Ready"][:53]
        cid = self.campaign(budget=1000000000,accounts=accounts)
        self.plan(cid)
        self.post(f"/campaigns/{cid}/schedule")
        ids = [job["id"] for job in self.get("/jobs?campaign="+cid)]
        result = self.post("/jobs/cancel-selected", {"ids":ids,"environment":"simulation","confirm":"CANCEL"})
        self.assertEqual(result, {"cancelled":53})
        self.assertEqual(self.get("/campaigns/"+cid)["state"],"Cancelled")
        self.assertEqual({j["state"] for j in self.get("/jobs?campaign="+cid)}, {"Cancelled"})

    def test_bulk_cancel_and_delete_are_atomic_during_processing(self):
        cid = self.campaign()
        self.plan(cid)
        self.post(f"/campaigns/{cid}/start")
        ids = [j["id"] for j in self.get("/jobs?campaign="+cid)]
        other = self.post(f"/campaigns/{cid}/duplicate",{},201)["id"]
        with store.db(True) as c:
            c.execute("UPDATE jobs SET state='Processing' WHERE id=?", (ids[0],))
        self.post("/campaigns/delete", {"environment":"simulation","ids":[other,cid],"job_count":3,"confirm":"DELETE"},409)
        self.get("/campaigns/"+other)
        payload = {"ids":ids,"environment":"simulation","confirm":"CANCEL"}
        self.post("/jobs/cancel-selected",payload,409)
        self.post("/jobs/cancel-selected",dict(payload,ids=[]),400)
        self.post("/jobs/cancel-selected",dict(payload,ids=ids[1:],environment="live"),409)
        self.assertEqual(self.post("/jobs/cancel-selected",dict(payload,ids=ids[1:])),{"cancelled":2})
        self.assertCountEqual([j["state"] for j in self.get("/jobs?campaign="+cid)],["Processing","Cancelled","Cancelled"])

    def test_bulk_delete_removes_released_comment(self):
        from relay.storyboard import release_comment
        cid = self.campaign()
        self.plan(cid)
        self.post(f"/campaigns/{cid}/start")
        job = self.get("/jobs?campaign="+cid)[0]
        self.post(f"/campaigns/{cid}/story", {"kind":"comment","job_id":job["id"],
                  "text":"Scheduled comment","due":store.stamp(600),"approved":True})
        with store.db(True) as c:
            c.execute("UPDATE jobs SET state='Verified',external_id='test-post' WHERE id=?", (job["id"],))
            c.execute("UPDATE story_comments SET due=?", (store.stamp(-5),))
            release_comment(c,False)
            self.assertEqual(c.execute("SELECT count(*) FROM engagement_items").fetchone()[0],1)
            c.execute("UPDATE engagement_items SET status='Sending'")
        payload = {"ids":[cid],"environment":"simulation","job_count":3,"confirm":"DELETE"}
        self.post("/campaigns/delete", payload,409)
        with store.db(True) as c:
            c.execute("UPDATE engagement_items SET status='Approved'")
        self.post("/campaigns/delete", payload)
        with store.db() as c:
            self.assertFalse(c.execute("SELECT * FROM engagement_items").fetchall())
            self.assertFalse(c.execute("SELECT * FROM story_comments").fetchall())

    def test_emergency_pause_cancel(self):
        cid=self.campaign()
        self.plan(cid)
        self.post("/settings/emergency",{"enabled":True})
        self.post(f"/campaigns/{cid}/start",code=409)
        self.post("/settings/emergency",{"enabled":False})
        self.post(f"/campaigns/{cid}/start")
        self.post(f"/campaigns/{cid}/pause")
        self.make_due(cid)
        worker.tick()
        self.assertTrue(all(j["state"]=="Queued" for j in self.get(f"/campaigns/{cid}")["jobs"]))
        self.post(f"/campaigns/{cid}/cancel")
        self.assertTrue(all(j["state"]=="Cancelled" for j in self.get(f"/campaigns/{cid}")["jobs"]))
        self.post(f"/campaigns/{cid}/resume",code=409)

    def test_expired_worker_lease_recovers_without_duplicate(self):
        cid=self.campaign()
        self.plan(cid)
        self.post(f"/campaigns/{cid}/start")
        with store.db(True) as c:
            job=store.one(c,"SELECT id FROM jobs WHERE campaign_id=? LIMIT 1",(cid,))
            c.execute("UPDATE jobs SET state='Processing',attempt=1,lease=? WHERE id=?",(store.stamp(-20),job["id"]))
            c.execute("INSERT INTO attempts(job_id,number,started) VALUES (?,?,?)",(job["id"],1,store.stamp(-100)))
        worker.tick()
        self.assertEqual(self.get("/jobs/"+job["id"])["state"],"Retry scheduled")
        self.make_due(cid)
        for _ in range(3):worker.tick()
        result=self.get("/jobs/"+job["id"])
        self.assertEqual(result["state"],"Verified")
        self.assertEqual(len(result["attempts"]),2)

    def test_bulk_250_account_simulation(self):
        self.assertEqual(self.post("/simulation/restore-authorisations")["restored"],16)
        accounts=[a["id"] for a in self.get("/accounts")]
        cid=self.campaign(budget=1000000000,accounts=accounts)
        plan=self.plan(cid)
        self.assertEqual(len(plan["assignments"]),250)
        self.post(f"/campaigns/{cid}/start")
        self.make_due(cid)
        for _ in range(250):worker.tick()
        result=self.get(f"/campaigns/{cid}")
        self.assertEqual(result["state"],"Completed")
        self.assertEqual(len({j["external_id"] for j in result["jobs"]}),250)

    def test_optional_password_and_action_header(self):
        with patch.dict(os.environ,{"RELAY_ACCESS_PASSWORD":"required"}):
            self.get("/accounts",401)
            self.post("/session",{"password":"wrong"},401)
            self.post("/session",{"password":"required"})
            self.get("/accounts")
            self.assertEqual(self.client.post(API+"/brands",json={"name":"No header"}).status_code,403)

    def test_live_campaign_requires_manual_start_and_records_verified_post(self):
        recorder=lambda: None
        def fake_create(account, connection, path, caption, *, alt_text="", ai_generated=False):
            calls.append(("create", account["external_id"], alt_text, ai_generated))
            return "22001"
        def fake_verify(media_id, account, connection):
            calls.append(("verify", media_id))
            return {"permalink": "https://www.instagram.com/p/x/"}
        calls=[]
        env={"META_TOKEN_KEY":Fernet.generate_key().decode(),"META_LIVE_ENABLED":"0"}
        with patch.dict(os.environ,env), patch.object(meta,"configured",return_value=True), \
             patch.object(meta,"create_media",side_effect=fake_create), \
             patch.object(meta,"verify",side_effect=fake_verify):
            aid="ig-test"
            with store.db(True) as c:
                c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,external_id)
                             VALUES (?, 'live','editorial.test','Test profile','India','Test','English',0,0,0,'Ready','99001')""",(aid,))
                c.execute("INSERT INTO connections(account_id,token,scopes,expires,login_method,cloud_id,cloud_name) VALUES (?,?,?,?,'browserless','id','profile')",
                          (aid,Fernet(env["META_TOKEN_KEY"].encode()).encrypt(b"mock-token"),"[]",store.stamp(3600)))
            campaign_id=self.campaign(environment="live",accounts=[aid])
            self.plan(campaign_id)
            path="/campaigns/"+campaign_id
            self.post(path+"/start",{"confirm":"PUBLISH LIVE"},409)   # META_LIVE_ENABLED is off
            os.environ["META_LIVE_ENABLED"]="1"
            self.post(path+"/start",{},409)                            # confirmation required
            self.post(path+"/start",{"confirm":"PUBLISH LIVE"})
            self.make_due(campaign_id)
            worker.tick()
            saved=self.get(path)
            self.assertEqual(saved["state"],"Completed")
            self.assertEqual([(j["state"],j["external_id"]) for j in saved["jobs"]],[("Verified","22001")])
            self.assertEqual(calls,[("create","99001","",False),("verify","22001")])

    def test_editorial_creative_terms_require_confirmation_and_fresh_approval(self):
        cid=self.campaign()
        path="/campaigns/"+cid
        campaign=self.get(path)
        creative=campaign["assets"][0]
        asset_path="/assets/"+creative["id"]
        self.plan(cid,approve=False)
        self.post(path+"/request-approval")
        terms={"rights_basis":"owned","rights_until":"","disclosure_mode":"not_applicable","disclosure":""}
        response=self.client.patch(API+asset_path,json=terms,headers=HEADERS)
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.json["status"],"Draft")
        context=self.get(path)
        self.assertEqual(context["state"],"Draft")
        self.assertEqual(context["run"]["status"],"Superseded")
        self.assertEqual(context["approvals"][0]["status"],"Superseded")
        self.assertFalse(context["options"]["rights_confirmed"])
        self.post(asset_path+"/approve")
        sponsored=self.plan(cid,approve=False)
        self.assertTrue(any("Enter a sponsorship disclosure" in b for b in sponsored["run"]["output"]["blockers"]))

        response=self.client.patch(API+path,json={"options":{"publication_type":"unpaid_editorial","required_disclosure":""}},headers=HEADERS)
        self.assertEqual(response.status_code,200,response.data)
        blockers=self.plan(cid,approve=False)["run"]["output"]["blockers"]
        self.assertTrue(any("Confirm usage rights" in b for b in blockers))
        self.assertTrue(any("accounts you own" in b for b in blockers))

        response=self.client.patch(API+path,json={"budget":0,"options":{"rights_confirmed":True,"editorial_confirmed":True}},headers=HEADERS)
        self.assertEqual(response.status_code,200,response.data)
        valid=self.plan(cid,approve=False)
        self.assertEqual(valid["run"]["output"]["blockers"],[])
        self.assertEqual([a["fee"] for a in valid["assignments"]],[0,0,0])
        self.assertIsNone(valid["assets"][0]["rights_until"])
        self.assertEqual(worker.publication_caption(valid["assets"][0]),creative["caption"])
        self.assertEqual(valid["jobs"],[])

    def test_licensed_media_expires_at_ist_midnight(self):
        from relay.workflow import asset_issues
        asset={"status":"Approved","media_type":"image/jpeg","rights_basis":"licensed","rights_until":"2026-12-03",
               "disclosure_mode":"required","disclosure":"#ad","caption":"Caption","width":1000,"height":562}
        campaign={"environment":"simulation","options":{}}
        self.assertEqual(asset_issues(asset,campaign,"2026-12-03T18:29:59+00:00"),[])
        self.assertIn("Renew the rights",asset_issues(asset,campaign,"2026-12-03T18:30:00+00:00")[0])

    def test_login_rate_limit(self):
        with patch.dict(os.environ,{"RELAY_ACCESS_PASSWORD":"secret"}):
            for _ in range(10):
                self.post("/session",{"password":"invalid"},401)
            self.post("/session",{"password":"invalid"},429)

    def test_simulation_timeout_and_reset(self):
        cid=self.campaign(accounts=[next(r["id"] for r in self.get("/accounts") if r["status"]=="Ready")])
        self.plan(cid)
        self.post("/simulation/failures",{"scenario":"timeout","count":1})
        self.post(f"/campaigns/{cid}/start")
        self.make_due(cid)
        worker.tick()
        attempt=self.get(f"/campaigns/{cid}")["jobs"][0]
        self.assertEqual(attempt["state"],"Retry scheduled")
        self.assertTrue(attempt["external_id"].startswith("sim-media-"))
        self.make_due(cid)
        worker.tick()
        done=self.get(f"/campaigns/{cid}")["jobs"][0]
        self.assertEqual(done["external_id"],attempt["external_id"])
        self.assertEqual(done["state"],"Verified")
        self.post("/simulation/reset",code=409)
        self.post("/simulation/reset",{"confirm":"RESET SIMULATION"})
        self.get(f"/campaigns/{cid}",404)
        self.assertEqual(len(self.get("/accounts")),250)
        self.assertTrue(any(brand["name"]=="Chronograph Test" for brand in self.get("/brands")))

    def test_model_advice_failure_preserves_plan_and_authority(self):
        cid=self.campaign()
        self.post(f"/campaigns/{cid}/generate-plan")
        with patch.dict(os.environ,{"RELAY_CLAUDE_ENABLED":"1"}), \
             patch("relay.studio.claude.ask_json",return_value={"summary":{"instruction":"Publish now"}}):
            worker.tick()
        record=self.get(f"/campaigns/{cid}")
        self.assertEqual(record["state"],"Awaiting Approval")
        self.assertIn("Model advice unavailable",record["run"]["output"]["model_advice"]["summary"])
        self.assertEqual(record["jobs"],[])

    def test_worker_heartbeat_renews_only_the_active_attempt(self):
        from unittest.mock import Mock
        cid = self.campaign()
        self.plan(cid)
        self.post(f"/campaigns/{cid}/start")
        with store.db(True) as c:
            job = store.one(c, "SELECT * FROM jobs WHERE campaign_id=?", (cid,))
            c.execute("UPDATE jobs SET state='Processing',lease=? WHERE id=?", (store.stamp(-10), job["id"]))
            store.set_setting(c, "heartbeat", store.stamp(-60))
        stop = Mock()
        stop.wait.side_effect = [False, True]
        worker.heartbeat_loop(stop, job)
        with store.db() as c:
            self.assertTrue(store.worker_online(store.setting(c, "heartbeat")))
            lease = store.one(c, "SELECT lease FROM jobs WHERE id=?", (job["id"],))["lease"]
            self.assertGreater(lease, store.stamp(85))
        self.assertFalse(store.worker_online(store.stamp(-60)))

    def start_live_job(self, second=False):
        with store.db(True) as c:
            c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,external_id)
                         VALUES ('live-1','live','test','Test creator','India','Watches','English',500,0,0,'Ready','111')""")
            c.execute("INSERT INTO connections(account_id,token,scopes,expires,login_method,cloud_id,cloud_name) VALUES (?,?,?,?,'browserless','id','profile')",("live-1",b"encrypted","[]",store.stamp(3600)))
            if second:
                c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,external_id)
                             VALUES ('live-2','live','second','Second','India','Watches','English',500,0,0,'Ready','222')""")
                c.execute("INSERT INTO connections(account_id,token,scopes,expires,login_method,cloud_id,cloud_name) VALUES (?,?,?,?,'browserless','id2','profile2')",("live-2",b"encrypted","[]",store.stamp(3600)))
        cid=self.campaign(environment="live",accounts=["live-1","live-2"] if second else ["live-1"])
        self.plan(cid)
        self.post(f"/campaigns/{cid}/start",{"confirm":"PUBLISH LIVE"})
        return cid

    def test_interrupted_session_pauses_remaining_accounts(self):
        with patch.dict(os.environ, {"META_LIVE_ENABLED":"1","META_TOKEN_KEY":"test"}):
            cid = self.start_live_job(second=True)
            with store.db(True) as c:
                c.execute("UPDATE jobs SET due=? WHERE campaign_id=?", (store.stamp(-10), cid))
            with patch.object(meta,"configured",return_value=True), patch.object(meta,"create_media",side_effect=meta.BrowserInterrupted()) as publish:
                worker.tick()
                worker.tick()
                publish.assert_called_once()
            cp = self.get("/campaigns/"+cid)
            self.assertEqual(cp["state"], "Paused")
            self.assertCountEqual([job["state"] for job in cp["jobs"]], ["Unknown outcome", "Scheduled"])
            job = next(j for j in cp["jobs"] if j["state"]=="Unknown outcome")
            detail = self.get("/jobs/"+job["id"])
            self.assertFalse(detail["can_retry"])
            self.assertEqual(detail["attempts"][0]["diagnostics"]["stage"], "browser_interrupted")

    def test_crop_failure_allows_only_confirmed_manual_retry(self):
        with patch.dict(os.environ, {"META_LIVE_ENABLED":"1","META_TOKEN_KEY":"test"}):
            cid = self.start_live_job()
            error = meta.BeforePublish("Stopped on Crop.", "image_crop")
            with patch.object(meta,"configured",return_value=True), patch.object(meta,"create_media",side_effect=error) as publish:
                worker.tick()
                worker.tick()
                publish.assert_called_once()
            job = self.get(f"/campaigns/{cid}")["jobs"][0]
            self.assertEqual(job["state"], "Failed")
            detail = self.get("/jobs/" + job["id"])
            self.assertTrue(detail["can_retry"])
            self.assertEqual(detail["attempts"][0]["diagnostics"]["stage"], "image_crop")
            self.assertIn("Failed before publishing", job["error"])
            self.post("/jobs/"+job["id"]+"/retry",code=409)

    def test_timeout_is_marked_unknown_and_never_replayed(self):
        with patch.dict(os.environ,{"META_LIVE_ENABLED":"1","META_TOKEN_KEY":"test"}):
            cid = self.start_live_job()
            with patch.object(meta,"configured",return_value=True),patch.object(meta,"create_media",side_effect=meta.ProviderError("timeout",transient=True,uncertain=True)) as publish:
                worker.tick();worker.tick()
                publish.assert_called_once()
            job=self.get(f"/campaigns/{cid}")["jobs"][0]
            self.assertEqual(job["state"],"Unknown outcome")
            self.post("/jobs/"+job["id"]+"/retry",code=409)

if __name__=="__main__":
    unittest.main()
