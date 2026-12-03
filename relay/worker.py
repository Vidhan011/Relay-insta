import argparse
import logging
import os
import time

from . import media, meta
from .db import db, dump, emit, load, migrate, one, rows, set_setting, setting, stamp
from .seed import seed
from .workflow import Rejected, asset_issue, campaign, check_permission, generate, model_advice, publication_caption, settle, simulate, state

LOG = logging.getLogger("relay.worker")

def tick():
    advisory=None
    live=None
    live_enabled=os.getenv("META_LIVE_ENABLED")=="1"
    with db(True) as c:
        set_setting(c,"heartbeat",stamp())
        set_setting(c,"worker_live_enabled",int(live_enabled))
        run=one(c,"SELECT * FROM runs WHERE status='Queued' ORDER BY created LIMIT 1")
        if run:
            cp, plan=generate(c,run)
            advisory=(run["id"],cp,plan)
        for expired in rows(c,"SELECT jobs.*,campaigns.environment,accounts.handle FROM jobs JOIN campaigns ON campaigns.id=jobs.campaign_id JOIN assignments ON assignments.id=assignment_id JOIN accounts ON accounts.id=account_id WHERE jobs.state='Processing' AND lease<=?",(stamp(),)):
            if expired["environment"]=="live":
                settle(c,expired,"Unknown outcome",expired["external_id"],"Worker interrupted during live request. Verify publication in Meta before recovery.",{})
            else:
                settle(c,expired,"Retry scheduled",None,"Worker lease expired",{})
        if setting(c,"emergency")!="1" and setting(c,"worker_paused")!="1":
            job=one(c,"""SELECT jobs.*, campaigns.environment, assignments.account_id,assignments.asset_id,accounts.handle
                FROM jobs JOIN campaigns ON campaigns.id=jobs.campaign_id JOIN assignments ON assignments.id=assignment_id
                JOIN accounts ON accounts.id=account_id WHERE due<=? AND jobs.state IN ('Scheduled','Queued','Retry scheduled')
                AND campaigns.state IN ('Running','Scheduled') AND (campaigns.environment='simulation' OR ?)
                ORDER BY due,jobs.id LIMIT 1""",(stamp(),live_enabled))
            if job:
                c.execute("UPDATE jobs SET state='Processing',attempt=attempt+1,lease=?,updated=? WHERE id=?",(stamp(95),stamp(),job["id"]))
                job["attempt"]+=1
                c.execute("INSERT INTO attempts(job_id,number,started) VALUES (?,?,?)",(job["id"],job["attempt"],stamp()))
                cp=campaign(c,job["campaign_id"])
                emit(c,"attempt",f"Attempt {job['attempt']} started · @{job['handle']}",cp["id"],job["id"])
                if cp["state"]=="Scheduled":
                    state(c,cp["id"],"Running")
                asset=one(c,"SELECT * FROM assets WHERE id=?",(job["asset_id"],))
                account=one(c,"SELECT * FROM accounts WHERE id=?",(job["account_id"],))
                issue=check_permission(c,account) or asset_issue(asset,cp,stamp())
                if cp["ends"] and cp["ends"]<stamp():
                    issue="Campaign publication window has ended"
                if issue and not job["external_id"]:
                    settle(c,job,"Blocked",None,issue,{})
                elif job["environment"]=="simulation":
                    settle(c,job,*simulate(c,job))
                else:
                    live=(job,account,asset,one(c,"SELECT * FROM connections WHERE account_id=?",(account["id"],)))
    if live:
        perform_live(*live)
    if advisory and os.getenv("RELAY_LLM_KEY"):
        rid,cp,plan=advisory
        output=model_advice(cp,plan,os.getenv("RELAY_LLM_KEY"),os.getenv("RELAY_LLM_URL","https://api.openai.com/v1"),os.getenv("RELAY_LLM_MODEL"))
        if output:
            with db(True) as c:
                plan["model_advice"]=output
                c.execute("UPDATE runs SET output=? WHERE id=?",(dump(plan),rid))

def perform_live(job,account,asset,connection):
    external=job["external_id"]
    publish_started=bool(job["publish_started"])
    diagnostics={}
    stage="configuration"
    try:
        if not meta.configured() or os.getenv("META_LIVE_ENABLED")!="1":
            raise meta.ProviderError("Live publishing is disabled.")
        token=meta.credential(connection)
        route={"login":"unified"} if connection["login_method"]=="unified" else {}
        container=job["container_id"]
        if publish_started and not external:
            raise meta.ProviderError("A publish request was already started. Verify the outcome in Meta before any recovery.",uncertain=True)
        if not container and not external:
            stage="media_preflight"
            url,expected,details=media.execution_media(asset,f"{job['id']}.{job['attempt']}")
            diagnostics["media"]=details
            with db(True) as c:
                c.execute("UPDATE attempts SET diagnostics=? WHERE job_id=? AND number=?",
                          (dump({"stage":stage,**diagnostics}),job["id"],job["attempt"]))
            details.update(media.verify_public_jpeg(url,expected))
            stage="create_container"
            container=meta.create_container(account["external_id"],token,url,publication_caption(asset),**route)
            with db(True) as c:
                c.execute("UPDATE jobs SET container_id=? WHERE id=?",(container,job["id"]))
        if not external:
            stage="container_status"
            status=meta.container_status(container,token,**route)
            if status in ("IN_PROGRESS",None):
                raise meta.ProviderError("Meta still processing the container.",transient=True)
            if status=="PUBLISHED":
                raise meta.ProviderError("Container already published. Verify in Meta before recovery.",uncertain=True)
            if status!="FINISHED":
                raise meta.ProviderError(f"Meta rejected the unpublished container ({status}). Review the media before retrying.")
            with db(True) as c:
                cp=campaign(c,job["campaign_id"])
                if setting(c,"emergency")=="1" or cp["state"] in ("Paused","Cancelled") or setting(c,"worker_paused")=="1":
                    raise meta.ProviderError("Publishing suspended before sending the post.",transient=cp["state"]!="Cancelled")
                account=one(c,"SELECT * FROM accounts WHERE id=?",(account["id"],))
                asset=one(c,"SELECT * FROM assets WHERE id=?",(asset["id"],))
                issue=check_permission(c,account) or asset_issue(asset,cp,stamp())
                if issue:
                    raise meta.ProviderError(issue)
                claimed=c.execute("UPDATE jobs SET publish_started=1 WHERE id=? AND state='Processing' AND attempt=? AND publish_started=0",
                                  (job["id"],job["attempt"])).rowcount
                if claimed!=1:
                    raise meta.ProviderError("Publication claim changed. Reconcile the job before recovery.",uncertain=True)
            publish_started=True
            stage="media_publish"
            external=meta.publish(account["external_id"],token,container,**route)
            with db(True) as c:
                c.execute("UPDATE jobs SET external_id=? WHERE id=?",(external,job["id"]))
        stage="verify_post"
        result=("Verified",external,None,meta.verify(external,token,connection))
    except meta.ProviderError as error:
        diagnostics["provider"]=error.diagnostics
        if error.uncertain or (publish_started and not external):
            status="Unknown outcome"
        elif error.transient:
            status="Retry scheduled"
        else:
            status="Unknown outcome" if external else "Failed"
        result=(status,external,str(error),{})
    except Rejected as error:
        result=("Unknown outcome" if publish_started or external else "Failed",external,str(error),{})
    except (ValueError,KeyError,TypeError,ImportError):
        result=("Unknown outcome" if publish_started or external else "Failed",external,"Live integration configuration or credential is invalid.",{})
    with db(True) as c:
        settle(c,job,*result,{"stage":stage,**diagnostics})

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--once",action="store_true")
    args=parser.parse_args()
    migrate()
    seed()
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        while True:
            try:
                tick()
            except Exception:
                LOG.exception("Worker tick failed")
            if args.once:
                return
            time.sleep(0.85)
    except KeyboardInterrupt:
        return

if __name__=="__main__":
    from dotenv import load_dotenv
    load_dotenv()
    main()
