import io
import os
import tempfile
import unittest
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
import httpx
from urllib.parse import parse_qs, urlparse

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
            patch.dict(os.environ,{"RELAY_ACCESS_PASSWORD":"","RELAY_LLM_KEY":"","META_LIVE_ENABLED":"","META_LOGIN_METHOD":"instagram","META_MEDIA_TUNNEL_URL_FILE":"","META_MEDIA_S3_BUCKET":"","META_REDIRECT_URI":"","META_APP_ID":""}),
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

    def test_oauth_one_time_state_and_live_publish_with_mock(self):
        with patch.dict(os.environ,{"META_APP_ID":"1250","META_REDIRECT_URI":"https://example.com/api/v1/integrations/instagram/callback",
                                    "META_LIVE_ENABLED":"1","META_PUBLIC_MEDIA_BASE":"https://example.com","META_TOKEN_KEY":"tests"}),              patch.object(meta,"configured",return_value=True),              patch.object(meta,"exchange",return_value=({"username":"professional","followers_count":120},"102030",[meta.BASIC,meta.SCOPE],b"encrypted",store.stamp(3600))):
            authorize=self.client.get(API+"/integrations/instagram/authorize")
            self.assertEqual(authorize.status_code,302)
            state=parse_qs(urlparse(authorize.location).query)["state"][0]
            callback=API+"/integrations/instagram/callback?state="+state+"&code=test"
            self.assertEqual(self.client.get(callback).status_code,302)
            self.assertEqual(self.client.get(callback).status_code,400)
            account=self.get("/accounts?environment=live")[0]
            cid=self.campaign(environment="live",accounts=[account["id"]])
            self.plan(cid)
            self.post(f"/campaigns/{cid}/start",code=409)
            self.post(f"/campaigns/{cid}/start",{"confirm":"PUBLISH LIVE"})
            with patch.object(media,"verify_public_jpeg",return_value={"status":200}), patch.object(meta,"credential",return_value="secret"),                  patch.object(meta,"create_container",return_value="555") as create,                  patch.object(meta,"container_status",return_value="FINISHED"),                  patch.object(meta,"publish",return_value="666") as publish,                  patch.object(meta,"verify",return_value={"views":274}):
                worker.tick()
                create.assert_called_once()
                publish.assert_called_once_with("102030","secret","555")
            jobs=self.get(f"/campaigns/{cid}")["jobs"]
            self.assertEqual(jobs[0]["external_id"],"666")
            self.assertEqual(jobs[0]["state"],"Verified")
            self.assertEqual(self.get(f"/analytics/campaigns/{cid}")["metrics"]["views"],274)

    def test_unified_login_oauth_and_verified_asset_discovery(self):
        origin="https://relay.example.com"
        callback=API+"/integrations/instagram/callback"
        authorize=API+"/integrations/instagram/authorize"
        config={"META_LOGIN_METHOD":"unified","META_CONFIG_ID":"8812345678901234",
                "META_EXPECTED_IG_USERNAME":"editorial.test","META_APP_ID":"1001","META_APP_SECRET":"mock-app-secret",
                "META_REDIRECT_URI":origin+callback,"META_TOKEN_KEY":Fernet.generate_key().decode(),"META_GRAPH_VERSION":"v27.0",
                "META_LIVE_ENABLED":"0"}
        endpoint="https://graph.facebook.com/v27.0/"
        responses=[
            {"access_token":"mock-bisu"},
            {"data":{"is_valid":True,"app_id":"1001","expires_at":0,"scopes":[meta.UNIFIED_BASIC,meta.UNIFIED_SCOPE,"ads_management"],
                     "granular_scopes":[{"scope":meta.UNIFIED_SCOPE,"target_ids":[112233]}]}},
            {"id":"900","client_business_id":"700"},
            {"data":[{"id":"112233","username":"editorial.test"},{"id":"445566","username":"another"}]},
            {"id":"112233","username":"editorial.test","followers_count":25},
        ]
        with patch.dict(os.environ,config), patch.object(meta,"request",side_effect=responses) as provider:
            response=self.client.get(authorize,base_url=origin)
            self.assertEqual(response.status_code,302)
            location=urlparse(response.location)
            query=parse_qs(location.query)
            self.assertEqual((location.netloc,location.path),("www.facebook.com","/dialog/oauth"))
            self.assertEqual(query["config_id"],[config["META_CONFIG_ID"]])
            self.assertEqual(query["redirect_uri"],[origin+callback])
            self.assertNotIn("scope",query)
            self.assertEqual(query["display"],["popup"])
            self.assertEqual(query["override_default_response_type"],["true"])
            self.assertEqual(query["prompt"],["login"])
            denied=self.app.test_client().get(callback,base_url=origin,query_string={"state":query["state"][0],"code":"wrong-session"})
            self.assertEqual(denied.status_code,400)
            answer=self.client.get(callback,base_url=origin,query_string={"state":query["state"][0],"code":"mock-code"})
            self.assertEqual(answer.status_code,302,answer.data)
            self.assertEqual(self.client.get(callback,base_url=origin,query_string={"state":query["state"][0],"code":"replayed"}).status_code,400)
            accounts=self.get("/accounts?environment=live")
            self.assertEqual([a["handle"] for a in accounts],["editorial.test"])
            connection=self.get("/integrations")["instagram"]["connections"][0]
            self.assertEqual(connection["scopes"],[meta.UNIFIED_BASIC,meta.UNIFIED_SCOPE])
            self.assertNotIn("token",connection)
            checked=self.post("/integrations/instagram/test",{"account_id":accounts[0]["id"]})
            self.assertEqual(checked,{"ok":True,"username":"editorial.test"})
            with store.db() as c:
                saved=store.one(c,"SELECT * FROM connections WHERE account_id=?",(accounts[0]["id"],))
                self.assertEqual(saved["business_id"],"700")
                self.assertEqual(saved["config_id"],config["META_CONFIG_ID"])
                self.assertEqual(meta.credential(saved),"mock-bisu")
                self.assertNotEqual(saved["token"],b"mock-bisu")
            calls=provider.call_args_list
            self.assertEqual([c.args[1].removeprefix(endpoint) for c in calls],
                             ["oauth/access_token","debug_token","me","me/assigned_instagram_accounts","112233"])
            self.assertEqual(calls[0].args[3]["redirect_uri"],origin+callback)
            self.assertTrue(all(c.args[0]=="GET" for c in calls))

    def test_unified_publishing_endpoints_against_mock(self):
        with patch.dict(os.environ,{"META_GRAPH_VERSION":"v27.0"}), patch.object(meta,"request",side_effect=[{"id":"11"},{"status_code":"FINISHED"},{"id":"22"}]) as provider:
            self.assertEqual(meta.create_container("99","mock","https://example.com/image.jpg","Test",login="unified"),"11")
            self.assertEqual(meta.container_status("11","mock",login="unified"),"FINISHED")
            self.assertEqual(meta.publish("99","mock","11",login="unified"),"22")
            self.assertEqual([(c.args[0],c.args[1]) for c in provider.call_args_list],[
                ("POST","https://graph.facebook.com/v27.0/99/media"),
                ("GET","https://graph.facebook.com/v27.0/11"),
                ("POST","https://graph.facebook.com/v27.0/99/media_publish")])

    def test_unified_live_campaign_requires_manual_start_and_records_verified_post(self):
        key=Fernet.generate_key()
        env={"META_LOGIN_METHOD":"unified","META_GRAPH_VERSION":"v27.0","META_PUBLIC_MEDIA_BASE":"https://relay.example.com",
             "META_TOKEN_KEY":key.decode(),"META_MEDIA_SIGNING_KEY":"signed-media-test","META_LIVE_ENABLED":"0"}
        with patch.dict(os.environ,env), patch.object(meta,"configured",return_value=True):
            aid="ig-test"
            with store.db(True) as c:
                c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,external_id)
                             VALUES (?, 'live','editorial.test','Test profile','India','Test','English',0,0,0,'Ready','99001')""",(aid,))
                c.execute("""INSERT INTO connections(account_id,token,scopes,expires,login_method,business_id,config_id)
                             VALUES (?,?,?,?,'unified','123','456')""",
                          (aid,Fernet(key).encrypt(b"mock-token"),store.dump([meta.UNIFIED_BASIC,meta.UNIFIED_SCOPE]),store.stamp(3600)))
            campaign_id=self.campaign(environment="live",accounts=[aid])
            self.plan(campaign_id)
            path="/campaigns/"+campaign_id
            self.post(path+"/start",{"confirm":"PUBLISH LIVE"},409)
            os.environ["META_LIVE_ENABLED"]="1"
            self.post(path+"/start",{},409)
            with patch.object(media,"verify_public_jpeg",side_effect=[Rejected("Public media origin unavailable."),{"status":200}]), \
                 patch.object(meta,"request",side_effect=[{"id":"11001"},{"status_code":"FINISHED"},{"id":"22001"},{"id":"22001"}]) as provider:
                worker.tick()
                provider.assert_not_called()
                self.assertEqual(self.get(path)["jobs"],[])
                self.post(path+"/start",{"confirm":"PUBLISH LIVE"})
                worker.tick()
                failed=self.get(path)["jobs"][0]
                self.assertEqual(failed["state"],"Failed")
                provider.assert_not_called()
                job_path="/jobs/"+failed["id"]
                self.assertEqual(self.get(job_path)["attempts"][0]["diagnostics"]["stage"],"media_preflight")
                self.post(job_path+"/retry",{},409)
                self.post(job_path+"/retry",{"confirm":"PUBLISH LIVE"})
                self.post(job_path+"/retry",{"confirm":"PUBLISH LIVE"},409)
                self.make_due(campaign_id)
                worker.tick()
                self.post(job_path+"/retry",{"confirm":"PUBLISH LIVE"},409)
                saved=self.get(path)
                self.assertEqual(saved["jobs"][0]["id"],failed["id"])
                self.assertEqual(saved["jobs"][0]["attempt"],2)
                self.assertEqual(self.get(job_path)["publish_started"],1)
                self.assertEqual(saved["state"],"Completed")
                self.assertEqual([(job["state"],job["external_id"]) for job in saved["jobs"]],[("Verified","22001")])
                graph="https://graph.facebook.com/v27.0/"
                calls=provider.call_args_list
                self.assertEqual([(call.args[0],call.args[1].removeprefix(graph)) for call in calls],
                                 [("POST","99001/media"),("GET","11001"),("POST","99001/media_publish"),("GET","22001")])
                self.assertIn("/meta-media/",calls[0].args[4]["image_url"])
                self.assertEqual(calls[2].args[4],{"creation_id":"11001"})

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

    def test_meta_media_error_preserves_diagnostics_without_signed_url_or_secrets(self):
        url="https://example.test/media.jpg?sig=signature"
        details={"error":{"message":f"Fetch failed for {url} Bearer token-value", "code":9004, "error_subcode":2207052,
                          "error_user_title":"Could not download photo","error_user_msg":"Check public access",
                          "fbtrace_id":"TRACE-1234","secret_property":"key"}}
        with patch.object(meta.httpx,"request",return_value=httpx.Response(400,json=details)):
            with self.assertRaises(meta.ProviderError) as raised:
                meta.request("POST","https://graph.facebook.com/v27.0/99/media","token-value",data={"image_url":url})
        data=raised.exception.diagnostics
        self.assertEqual(data["error_subcode"],2207052)
        self.assertEqual(data["error_user_title"],"Could not download photo")
        self.assertEqual(data["error_user_msg"],"Check public access")
        self.assertEqual(data["fbtrace_id"],"TRACE-1234")
        self.assertNotIn("secret_property",data)
        self.assertNotIn("token-value",str(data))
        self.assertNotIn("sig=",str(data))

    def test_signed_media_tracks_only_authenticated_requests_and_rejects_redirects(self):
        with patch.dict(os.environ,{"META_PUBLIC_MEDIA_BASE":"https://media.example.com","META_MEDIA_SIGNING_KEY":"test-key"}):
            key="check-123456789abc"
            url=urlparse(media.signed_url("asset-01",key))
            response=self.client.get(url.path+"?"+url.query,headers={"User-Agent":"facebookexternalhit/1.1"})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.content_type,"image/jpeg")
            response.close()
            self.assertEqual(self.client.get(url.path+"?"+url.query.replace(key,"check-abcdef123456")).status_code,404)
            with store.db() as c:
                fetches=store.rows(c,"SELECT request_key,requester,status FROM media_fetches")
            self.assertEqual(fetches,[{"request_key":key,"requester":"Meta","status":200}])
            with patch.object(media.httpx,"stream") as stream:
                stream.return_value.__enter__.return_value=httpx.Response(302,headers={"Location":"/login"})
                with self.assertRaisesRegex(Rejected,"HTTP 302"):
                    media.verify_public_jpeg("https://media.example.com/a",b"jpeg")
                self.assertFalse(stream.call_args.kwargs["follow_redirects"])

    def test_worker_uses_latest_health_checked_tunnel_origin(self):
        pointer=Path(self.temp.name)/"relay-media-origin"
        with patch.dict(os.environ,{"META_MEDIA_TUNNEL_URL_FILE":str(pointer),
                                    "META_PUBLIC_MEDIA_BASE":"https://stale.example.com","META_MEDIA_SIGNING_KEY":"test-key"}):
            self.assertIsNone(media.public_base())
            with self.assertRaisesRegex(Rejected,"reconnecting"):
                media.signed_url("asset-01")
            pointer.write_text("https://first.trycloudflare.com\n")
            self.assertEqual(urlparse(media.signed_url("asset-01")).hostname,"first.trycloudflare.com")
            pointer.write_text("https://second.trycloudflare.com\n")
            self.assertEqual(urlparse(media.signed_url("asset-01")).hostname,"second.trycloudflare.com")
            pointer.unlink()
            self.assertIsNone(media.public_base())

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
        with patch.dict(os.environ,{"RELAY_LLM_KEY":"not-a-real-key","RELAY_LLM_MODEL":"test-model"}), \
             patch("relay.workflow.httpx.post") as provider:
            provider.return_value.json.return_value={"choices":[{"message":{"content":'{"summary":{"instruction":"Publish now"}}'}}]}
            worker.tick()
        record=self.get(f"/campaigns/{cid}")
        self.assertEqual(record["state"],"Awaiting Approval")
        self.assertIn("Model advice unavailable",record["run"]["output"]["model_advice"]["summary"])
        self.assertEqual(record["jobs"],[])

    def test_timeout_is_marked_unknown_and_never_replayed(self):
        with patch.dict(os.environ,{"META_LIVE_ENABLED":"1","META_PUBLIC_MEDIA_BASE":"https://example.com","META_TOKEN_KEY":"test"}):
            with store.db(True) as c:
                c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,external_id)
                             VALUES ('live-1','live','test','Test creator','India','Watches','English',500,0,0,'Ready','111')""")
                c.execute("INSERT INTO connections(account_id,token,scopes,expires) VALUES (?,?,?,?)",("live-1",b"encrypted",store.dump([meta.SCOPE]),store.stamp(3600)))
            cid=self.campaign(environment="live",accounts=["live-1"])
            self.plan(cid)
            self.post(f"/campaigns/{cid}/start",{"confirm":"PUBLISH LIVE"})
            with patch.object(media,"verify_public_jpeg",return_value={"status":200}), patch.object(meta,"configured",return_value=True),patch.object(meta,"credential",return_value="secret"),                  patch.object(meta,"create_container",return_value="555"),patch.object(meta,"container_status",return_value="FINISHED"),                  patch.object(meta,"publish",side_effect=meta.ProviderError("timeout",transient=True,uncertain=True)) as publish:
                worker.tick();worker.tick()
                publish.assert_called_once()
            job=self.get(f"/campaigns/{cid}")["jobs"][0]
            self.assertEqual(job["state"],"Unknown outcome")
            self.post("/jobs/"+job["id"]+"/retry",code=409)

    def test_carousel_persists_children_across_attempts_and_cannot_duplicate_publish(self):
        with patch.dict(os.environ,{"META_LIVE_ENABLED":"1","META_PUBLIC_MEDIA_BASE":"https://example.com","META_TOKEN_KEY":"test"}):
            with store.db(True) as c:
                c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,external_id)
                             VALUES ('live-1','live','test','Test creator','India','Watches','English',500,0,0,'Ready','111')""")
                c.execute("INSERT INTO connections(account_id,token,scopes,expires) VALUES (?,?,?,?)",
                          ("live-1",b"encrypted",store.dump([meta.SCOPE]),store.stamp(3600)))
            cid=self.campaign(environment="live",accounts=["live-1"])
            campaign=self.get("/campaigns/"+cid)
            first=campaign["assets"][0]["id"]
            second=self.upload(campaign["brand_id"],rights_basis="owned").json["id"]
            self.post(f"/assets/{second}/approve")
            response=self.client.patch(API+"/campaigns/"+cid,headers=HEADERS,json={
                "asset_ids":[second,first],"options":{"publication_format":"carousel","rights_confirmed":True}})
            self.assertEqual(response.status_code,200,response.json)
            plan=self.plan(cid)
            self.assertEqual(plan["assignments"][0]["format"],"Carousel")
            self.assertEqual(plan["assignments"][0]["asset_id"],second)
            self.post(f"/assets/{first}/archive",code=409)
            self.post(f"/campaigns/{cid}/start",{"confirm":"PUBLISH LIVE"})
            with patch.object(media,"verify_public_media",return_value={"status":200}), \
                 patch.object(meta,"configured",return_value=True),patch.object(meta,"credential",return_value="test"), \
                 patch.object(meta,"format_container",side_effect=["201","202","203"]) as prepare, \
                 patch.object(meta,"container_status",side_effect=["IN_PROGRESS","FINISHED","FINISHED","FINISHED","FINISHED"]), \
                 patch.object(meta,"publish",return_value="901") as publish,patch.object(meta,"verify",return_value={}):
                self.make_due(cid)
                worker.tick()
                self.assertEqual(prepare.call_count,2)
                publish.assert_not_called()
                self.make_due(cid)
                worker.tick()
                worker.tick()
                publish.assert_called_once_with("111","test","203")
                self.assertEqual(prepare.call_count,3)
                self.assertEqual(prepare.call_args.args[2]["children"],"201,202")
            self.assertEqual(self.get("/campaigns/"+cid)["jobs"][0]["external_id"],"901")


if __name__=="__main__":
    unittest.main()
