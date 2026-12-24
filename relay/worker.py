import argparse
import logging
import os
import threading
import time

from . import meta
from .db import MEDIA, db, dump, emit, load, migrate, one, rows, set_setting, setting, stamp
from .seed import seed
from .studio import claude, content, engagement, tokens
from .workflow import Rejected, asset_issue, campaign, check_permission, generate, publication_caption, settle, simulate, state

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
    if advisory and claude.available():
        rid,cp,plan=advisory
        output=claude.plan_advice(cp,plan)
        if output:
            with db(True) as c:
                plan["model_advice"]=output
                c.execute("UPDATE runs SET output=? WHERE id=? AND status IN ('Completed','Blocked')",(dump(plan),rid))


def perform_live(job,account,asset,connection):
    external=job["external_id"]
    publish_started=bool(job["publish_started"])
    diagnostics={}
    stage="configuration"
    try:
        if not meta.configured() or os.getenv("META_LIVE_ENABLED")!="1":
            raise meta.ProviderError("Live publishing is disabled.")
        if publish_started and not external:
            raise meta.ProviderError("An Instagram publish was already started. Check the account's profile before any recovery.",uncertain=True)
        asset_file=MEDIA/asset["file"]
        if not asset_file.is_file():
            raise meta.ProviderError("The stored image file is missing from this server.")
        with db(True) as c:
            cp=campaign(c,job["campaign_id"])
            if setting(c,"emergency")=="1" or cp["state"] in ("Paused","Cancelled") or setting(c,"worker_paused")=="1":
                raise meta.ProviderError("Publishing suspended before posting to Instagram.",transient=cp["state"]!="Cancelled")
            issue=check_permission(c,account) or asset_issue(asset,cp,stamp())
            if issue:
                raise meta.ProviderError(issue)
            claimed=c.execute("UPDATE jobs SET publish_started=1 WHERE id=? AND state='Processing' AND attempt=? AND publish_started=0",
                              (job["id"],job["attempt"])).rowcount
            if claimed!=1:
                raise meta.ProviderError("Publication claim changed. Reconcile the job before recovery.",uncertain=True)
        publish_started=True
        stage="photo_upload"
        diagnostics["media"]={"file":asset["file"],"bytes":asset_file.stat().st_size}
        if connection.get('login_method')=='unified' and os.getenv('RELAY_META_OAUTH')=='1':
            from . import graph
            external=graph.publish_photo(account,connection,asset,publication_caption(asset),job['campaign_id'])
        else:
            external=meta.create_media(account,connection,str(asset_file),publication_caption(asset),
                                       alt_text=asset.get("alt_text") or "",ai_generated=bool(asset.get("ai_generated")))
        with db(True) as c:
            c.execute("UPDATE jobs SET external_id=? WHERE id=?",(external,job["id"]))
        stage="verify_post"
        result=("Verified",external,None,meta.verify(external,account,connection))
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

def studio_loop(stop):
    """Claude drafting and token renewal run beside publishing, so a slow model call never delays a due post."""
    next_refresh=0
    while not stop.is_set():
        try:
            busy=content.run_next_task() is not None
            busy=engagement.tick() or busy
            if time.monotonic()>=next_refresh:
                if os.getenv("RAILWAY_PROJECT_ID"):
                    from .snapshots import snapshot
                    snapshot()
                tokens.refresh_due()
                next_refresh=time.monotonic()+600
        except Exception:
            LOG.exception("Studio loop failed")
            busy=False
        stop.wait(0.2 if busy else 2)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--once",action="store_true")
    args=parser.parse_args()
    migrate()
    seed()
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    stop=threading.Event()
    if not args.once:
        threading.Thread(target=studio_loop,args=(stop,),name="relay-studio",daemon=True).start()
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
    finally:
        stop.set()

if __name__=="__main__":
    from dotenv import load_dotenv
    load_dotenv()
    main()
