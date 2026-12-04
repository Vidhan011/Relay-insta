import json
import os
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from relay import app as server, chat, db as store, pacing


class AgentChatTests(unittest.TestCase):
    def setUp(self):
        self.resources=ExitStack()
        self.addCleanup(self.resources.close)
        root=Path(self.resources.enter_context(TemporaryDirectory()))
        for module,field,path in (
            ("db","DATA",root),("db","MEDIA",root/"media"),("seed","MEDIA",root/"media"),
            ("app","MEDIA",root/"media"),("media","MEDIA",root/"media"),("chat","MEDIA",root/"media")
        ):
            self.resources.enter_context(patch("relay."+module+"."+field,path))
        self.resources.enter_context(patch.dict(os.environ,{"RELAY_ACCESS_PASSWORD":"","META_LIVE_ENABLED":"0",
            "META_APP_ID":"","META_REDIRECT_URI":"","META_MEDIA_S3_BUCKET":"","META_PUBLIC_MEDIA_BASE":"https://example.com",
            "META_MEDIA_SIGNING_KEY":"fixture-key","RELAY_INTEL_LIVE_REPLIES":"1"}))
        self.client=server.create_app().test_client()
        with store.db(True) as c:
            c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,external_id)
                         VALUES ('live-test','live','test','Test','US','watches','English',0,0,0,'Ready','1001')""")
            c.execute("""INSERT INTO connections(account_id,token,scopes,expires,login_method)
                         VALUES ('live-test',X'01','["instagram_basic","instagram_content_publish","instagram_manage_comments"]',?,'unified')""",
                      (store.stamp(3600),))

    def request(self,path,method="GET",payload=None,status=200):
        response=self.client.open("/api/v1/agent-chat"+path,method=method,json=payload,headers={"X-Relay-Action":"1"})
        self.assertEqual(status,response.status_code,response.json)
        return response.json

    def test_chat_creates_editorial_asset_and_confirm_queues_once(self):
        tid=self.request("/threads","POST",{},201)["id"]
        self.request("/threads/"+tid,"POST",{"message":"Create a watch graphic and schedule it for test"},202)
        actions=[("create_card",{"headline":"An Hour of Focus","subtitle":"The field notes","name":"Test editorial card"}),
                 ("plan_post",{"asset_id":"$last_asset","account_id":"live-test","title":"An Hour of Focus",
                               "caption":"A quiet dial changes how we read time. #FieldWatch","when":""})]
        with patch.object(chat.codex_runtime,"run",return_value=({"message":"I prepared the graphic and post.",
                 "actions":[{"kind":kind,"arguments":json.dumps(args)} for kind,args in actions]}, {"tokens":130})):
            chat.tick()
        turn=self.request("/threads/"+tid)["turns"][0]
        self.assertEqual("complete",turn["state"])
        self.assertEqual(["done","ready"],[a["state"] for a in turn["actions"]])
        path="/actions/"+turn["actions"][1]["id"]+"/confirm"
        with store.db() as c:
            before=store.one(c,"SELECT COUNT(*) n FROM jobs")["n"]
        self.request(path,"POST",{"confirm":False},409)
        self.request(path,"POST",{"confirm":True},409)
        with patch.dict(os.environ,{"META_LIVE_ENABLED":"1"}),patch("relay.meta.publish") as publish:
            result=self.request(path,"POST",{"confirm":True})
            self.assertEqual(result,self.request(path,"POST",{"confirm":True}))
            publish.assert_not_called()
        with store.db() as c:
            self.assertEqual(before+1,store.one(c,"SELECT COUNT(*) n FROM jobs")["n"])
            job=store.one(c,"SELECT state,due FROM jobs WHERE campaign_id=?",(result["campaign_id"],))
            self.assertEqual("Scheduled",job["state"])
            self.assertEqual(result["scheduled"],job["due"])
            self.assertGreaterEqual(pacing.next_post_slot(c,"live-test",store.stamp()),pacing.add_minutes(job["due"],720))

    def test_post_and_reply_cooldowns_are_independent(self):
        settings=self.request("/accounts/live-test","PATCH",{"persona":"Watchmaker","post_minutes":600,"reply_minutes":4})
        self.assertEqual((600,4),(settings["post_minutes"],settings["reply_minutes"]))
        with store.db(True) as c:
            pacing.reserve(c,"live-test","reply")
            self.assertIsNone(pacing.next_action(c,"live-test","post"))
            self.assertGreaterEqual(pacing.next_action(c,"live-test","reply"),store.stamp(235))
            pacing.reserve(c,"live-test","post")
            self.assertGreaterEqual(pacing.next_action(c,"live-test","post"),store.stamp(35995))

    def test_provider_failure_persists_without_fabricating_actions(self):
        from relay.intelligence_models import ModelFailure
        tid=self.request("/threads","POST",{},201)["id"]
        self.request("/threads/"+tid,"POST",{"message":"Draft a caption"},202)
        with patch.object(chat.codex_runtime,"run",side_effect=ModelFailure("Quota exceeded",{})):
            chat.tick()
        turn=self.request("/threads/"+tid)["turns"][0]
        self.assertEqual("failed",turn["state"])
        self.assertEqual("Quota exceeded",turn["output"]["error"])
        self.assertEqual([],turn["actions"])

    def test_real_comment_action_checks_cooldown_and_sends_once_via_adapter(self):
        from relay.intelligence import thread_message
        with store.db(True) as c:
            c.execute("""INSERT INTO intel_threads VALUES
                ('thread-fixture','live',NULL,NULL,'live-test','comment','1234','reader','Reader',?)""",(store.stamp(),))
            thread_message(c,"thread-fixture",None,"comment","Is the dial matte?","incoming","received","1234")
        tid=self.request("/threads","POST",{},201)["id"]
        self.request("/threads/"+tid,"POST",{"message":"Draft a reply to the incoming comment"},202)
        output={"message":"I drafted a reply.","actions":[{"kind":"plan_reply","arguments":json.dumps(
            {"thread_id":"thread-fixture","text":"Yes, this dial has a matte finish."})}]}
        with patch.object(chat.codex_runtime,"run",return_value=(output,{})):
            chat.tick()
        action=self.request("/threads/"+tid)["turns"][0]["actions"][0]
        path="/actions/"+action["id"]+"/confirm"
        with patch("relay.meta.credential",return_value="test"),patch("relay.meta.graph",return_value={"id":"3456"}) as provider:
            provider.assert_not_called()
            confirmed=self.request(path,"POST",{"confirm":True})
            self.assertEqual("sent",confirmed["state"])
            self.assertEqual(confirmed,self.request(path,"POST",{"confirm":True}))
            provider.assert_called_once()

    def test_offline_media_reports_real_blocker_and_keeps_confirmation_ready(self):
        tid=self.request("/threads","POST",{},201)["id"]
        self.request("/threads/"+tid,"POST",{"message":"Create and schedule an editorial image"},202)
        actions=[("create_card",{"headline":"Digital watches"}),
                 ("plan_post",{"asset_id":"$last_asset","account_id":"live-test","title":"Digital watches",
                               "caption":"A second look at the display.","when":""})]
        with patch.object(chat.codex_runtime,"run",return_value=({"message":"Draft is ready.",
                 "actions":[{"kind":kind,"arguments":json.dumps(args)} for kind,args in actions]},{})):
            chat.tick()
        action=self.request("/threads/"+tid)["turns"][0]["actions"][1]
        path="/actions/"+action["id"]+"/confirm"
        with patch.dict(os.environ,{"META_LIVE_ENABLED":"1"}),patch("relay.media.hosting_configured",return_value=False):
            blocked=self.request(path,"POST",{"confirm":True},409)
        self.assertIn("public media gateway is offline",blocked["error"])
        self.assertEqual("ready",self.request("/threads/"+tid)["turns"][0]["actions"][1]["state"])
        with store.db() as c:
            self.assertIsNone(store.one(c,"SELECT id FROM campaigns WHERE name='Digital watches'"))

    def test_campaign_editorial_shortcut_keeps_original_creative_and_one_approval(self):
        with store.db(True) as c:
            source=chat.card(c,{"headline":"Editorial test"})
            brand=store.one(c,"SELECT id FROM brands LIMIT 1")["id"]
            draft=server.campaign_input(c,{"brand_id":brand,"name":"Quiet hours","environment":"live",
                "objective":"Brand awareness","brief":"Original editorial","budget":0,"account_ids":["live-test"],
                "asset_ids":[source["id"]],"options":{"publication_type":"unpaid_editorial"}})
        path="/api/v1/campaigns/"+draft["id"]+"/schedule-editorial"
        with patch.dict(os.environ,{"META_LIVE_ENABLED":"1"}):
            response=self.client.post(path,json={"confirm":True},headers={"X-Relay-Action":"1"})
            self.assertEqual(200,response.status_code,response.json)
            repeat=self.client.post(path,json={"confirm":True},headers={"X-Relay-Action":"1"})
            self.assertEqual(200,repeat.status_code,repeat.json)
        with store.db() as c:
            self.assertEqual("Draft",store.one(c,"SELECT status FROM assets WHERE id=?",(source["id"],))["status"])
            self.assertEqual(1,store.one(c,"SELECT COUNT(*) n FROM approvals WHERE campaign_id=?",(draft["id"],))["n"])
            self.assertEqual(1,store.one(c,"SELECT COUNT(*) n FROM jobs WHERE campaign_id=?",(draft["id"],))["n"])
