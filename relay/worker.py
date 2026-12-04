import argparse
import logging
import os
import time
from threading import Thread

from . import intelligence, media, meta, pacing
from .db import db, dump, emit, load, migrate, one, rows, set_setting, setting, stamp
from .seed import seed
from .workflow import Rejected, assignment_assets, assignment_issue, campaign, check_permission, generate, model_advice, publication_caption, settle, simulate, state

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
            job=one(c,"""SELECT jobs.*, campaigns.environment, assignments.account_id,assignments.asset_id,assignments.format,accounts.handle
                FROM jobs JOIN campaigns ON campaigns.id=jobs.campaign_id JOIN assignments ON assignments.id=assignment_id
                JOIN accounts ON accounts.id=account_id WHERE due<=? AND jobs.state IN ('Scheduled','Queued','Retry scheduled')
                AND campaigns.state IN ('Running','Scheduled') AND (campaigns.environment='simulation' OR ?)
                ORDER BY due,jobs.id LIMIT 1""",(stamp(),live_enabled))
            if job and job["environment"]=="live" and not job["external_id"]:
                allowed=pacing.next_action(c,job["account_id"],"post")
                if allowed and allowed>stamp():
                    cp=campaign(c,job["campaign_id"])
                    if cp["ends"] and allowed>cp["ends"]:
                        settle(c,job,"Blocked",None,"The account’s post cooldown extends beyond the campaign window.",{})
                    else:
                        c.execute("UPDATE jobs SET due=?,updated=? WHERE id=?",(allowed,stamp(),job["id"]))
                    job=None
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
                issue=check_permission(c,account) or assignment_issue(c,job["assignment_id"],asset["id"],cp,stamp())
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

def prepare_format(job,account,asset,token,route,diagnostics):
    external=account["external_id"]
    key=f"{job['id']}.{job['attempt']}"
    caption=publication_caption(asset)

    def preflight(item):
        url,expected,details=media.execution_media(item,key)
        diagnostics.setdefault("creative_checks",[]).append(details)
        details.update(media.verify_public_media(url,expected,item["media_type"]))
        return url

    if job["format"]=="Reel":
        return meta.format_container(external,token,{"media_type":"REELS","video_url":preflight(asset),"caption":caption},**route)
    with db() as c:
        files=assignment_assets(c,job["assignment_id"],asset["id"])
        prepared={item["position"]:item["external_id"] for item in rows(c,
            "SELECT * FROM carousel_containers WHERE job_id=?",(job["id"],))}
    if not 2<=len(files)<=10:
        raise Rejected("Regenerate the approved carousel with 2 to 10 slides.")
    for position,item in enumerate(files):
        if position not in prepared:
            child=meta.format_container(external,token,{"image_url":preflight(item),"is_carousel_item":"true"},**route)
            with db(True) as c:
                c.execute("INSERT INTO carousel_containers VALUES (?,?,?)",(job["id"],position,child))
            prepared[position]=child
    children=[prepared[i] for i in range(len(files))]
    statuses=[meta.container_status(child,token,**route) for child in children]
    if any(status not in ("IN_PROGRESS","FINISHED",None) for status in statuses):
        raise Rejected("Meta rejected a carousel slide. Check its encoding and the public media response.")
    if any(status!="FINISHED" for status in statuses):
        raise meta.ProviderError("Meta is processing carousel slides.",transient=True)
    return meta.format_container(external,token,{"media_type":"CAROUSEL","children":",".join(children),"caption":caption},**route)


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
            if job.get("format") in ("Reel","Carousel"):
                stage="prepare_"+job["format"].casefold()
                container=prepare_format(job,account,asset,token,route,diagnostics)
            else:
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
                issue=check_permission(c,account) or assignment_issue(c,job["assignment_id"],asset["id"],cp,stamp())
                if issue:
                    raise meta.ProviderError(issue)
                allowed=pacing.next_action(c,account["id"],"post")
                if allowed and allowed>stamp():
                    c.execute("UPDATE jobs SET state='Retry scheduled',due=?,lease=NULL,updated=? WHERE id=?",
                              (allowed,stamp(),job["id"]))
                    c.execute("UPDATE attempts SET completed=?,result=? WHERE job_id=? AND number=?",
                              (stamp(),"Cooldown",job["id"],job["attempt"]))
                    return
                claimed=c.execute("UPDATE jobs SET publish_started=1 WHERE id=? AND state='Processing' AND attempt=? AND publish_started=0",
                                  (job["id"],job["attempt"])).rowcount
                if claimed!=1:
                    raise meta.ProviderError("Publication claim changed. Reconcile the job before recovery.",uncertain=True)
                pacing.reserve(c,account["id"],"post")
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

def intelligence_loop():
    while True:
        try:
            with db(True) as c:
                set_setting(c,"intel_heartbeat",stamp())
            for _ in range(24):
                if not intelligence.tick():
                    break
            from .instagram_v2 import tick as sync_instagram
            sync_instagram()
        except Exception:
            LOG.exception("Intelligence worker tick failed")
        time.sleep(1)


def chat_loop():
    from .chat import tick as chat_tick
    while True:
        try:
            chat_tick()
        except Exception:
            LOG.exception("Chat worker tick failed")
        time.sleep(1)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--once",action="store_true")
    args=parser.parse_args()
    migrate()
    seed()
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not args.once:
        Thread(target=intelligence_loop,daemon=True,name="relay-intelligence").start()
        Thread(target=chat_loop,daemon=True,name="relay-agent-chat").start()
    try:
        while True:
            try:
                tick()
            except Exception:
                LOG.exception("Worker tick failed")
            if args.once:
                intelligence.tick()
                return
            time.sleep(0.85)
    except KeyboardInterrupt:
        return

if __name__=="__main__":
    from dotenv import load_dotenv
    load_dotenv()
    main()
