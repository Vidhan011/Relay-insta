import hashlib
import os
from .lifecycle import lifecycle
from .planning import asset_issue, asset_issues, build_plan, campaign_issues, editorial

from .db import db, dump, emit, load, now, one, rows, set_setting, setting, stamp, uid

class Rejected(Exception):
    def __init__(self, message, code=409):
        super().__init__(message)
        self.code = code

FINISHED = ("Verified","Failed","Blocked","Cancelled","Unknown outcome")

def campaign(c, cid):
    item = one(c, "SELECT campaigns.*, brands.name AS brand FROM campaigns JOIN brands ON brands.id=brand_id WHERE campaigns.id=?", (cid,))
    if not item:
        raise Rejected("Campaign not found.",404)
    for name in ("audience","options"):
        item[name] = load(item[name])
    return item

def last_run(c, cid):
    run = one(c,"SELECT * FROM runs WHERE campaign_id=? ORDER BY version DESC LIMIT 1",(cid,))
    if run:
        run["output"] = load(run["output"])
        run["steps"] = rows(c,"SELECT agent,status,output FROM steps WHERE run_id=? ORDER BY position",(run["id"],))
        for step in run["steps"]:
            step["output"] = load(step["output"])
    return run

def get_job_list(c, cid=None, environment="simulation"):
    return rows(c,"""SELECT jobs.*, accounts.name account, accounts.handle, assets.name asset, assignments.fee,
        campaigns.name campaign, campaigns.currency, campaigns.environment
        FROM jobs JOIN assignments ON assignments.id=jobs.assignment_id JOIN accounts ON accounts.id=assignments.account_id
        JOIN assets ON assets.id=assignments.asset_id JOIN campaigns ON campaigns.id=jobs.campaign_id
        WHERE campaigns.environment=? AND (? IS NULL OR jobs.campaign_id=?)
        AND (jobs.state IN ('Scheduled','Queued','Retry scheduled','Processing') OR jobs.id IN (
          SELECT j.id FROM jobs j JOIN campaigns cp ON cp.id=j.campaign_id
          WHERE cp.environment=? AND (? IS NULL OR j.campaign_id=?) ORDER BY j.updated DESC LIMIT 1500
        )) ORDER BY jobs.updated DESC""",(environment,cid,cid,environment,cid,cid))

def check_permission(c, account):
    if account["status"] != "Ready":
        return account["status"]
    if account["environment"] == "live":
        from . import meta
        conn = one(c,"SELECT * FROM connections WHERE account_id=?",(account["id"],))
        if not meta.browser(conn):
            return meta.LEGACY_MESSAGE
    return ""

def publication_caption(asset):
    lines=[asset["caption"]]
    if asset["disclosure_mode"]=="required":
        lines.append(asset["disclosure"])
    return "\n\n".join(line for line in lines if line)

def state(c, cid, value):
    c.execute("UPDATE campaigns SET state=?,updated=? WHERE id=?",(value,stamp(),cid))

def supersede_plan(c,cid):
    c.execute("UPDATE approvals SET status='Superseded' WHERE campaign_id=? AND status='Pending'",(cid,))
    c.execute("""UPDATE runs SET status='Superseded' WHERE id=(SELECT id FROM runs WHERE campaign_id=? ORDER BY version DESC LIMIT 1)
                 AND status IN ('Completed','Blocked')""",(cid,))

def queue_plan(c, cp):
    cid = cp["id"]
    if "generate-plan" not in lifecycle(cp, None, [])["actions"]:
        raise Rejected("Planning requires a draft or a campaign awaiting approval.")
    latest = last_run(c,cid)
    rid = uid("run")
    supersede_plan(c, cid)
    c.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?)",(rid,cid,1+latest["version"] if latest else 1,"Queued",dump(cp),"{}",stamp()))
    state(c,cid,"Planning")
    emit(c,"plan","Orchestration run queued",cid)

def generate(c, run):
    cid,rid=run["campaign_id"],run["id"]
    cp=campaign(c,cid)
    sources = rows(c,"SELECT accounts.* FROM accounts JOIN selections ON account_id=accounts.id WHERE campaign_id=?",(cid,))
    assets = rows(c,"SELECT assets.* FROM assets JOIN campaign_assets ON asset_id=assets.id WHERE campaign_id=? ORDER BY assets.created,assets.id",(cid,))
    posts = rows(c, """SELECT p.*,a.handle FROM story_posts p JOIN accounts a ON a.id=p.account_id
                        WHERE p.campaign_id=? ORDER BY p.due,p.id""", (cid,))
    sources.extend(rows(c, """SELECT * FROM accounts WHERE id IN (SELECT account_id FROM story_posts WHERE campaign_id=?)
                              AND id NOT IN (SELECT account_id FROM selections WHERE campaign_id=?)""", (cid, cid)))
    assets.extend(rows(c, """SELECT *,1 story_only FROM assets WHERE id IN (SELECT asset_id FROM story_posts WHERE campaign_id=?)
                             AND id NOT IN (SELECT asset_id FROM campaign_assets WHERE campaign_id=?) ORDER BY id""", (cid, cid)))
    permissions = {a["id"]: check_permission(c, a) for a in sources}
    plan, steps, proposals = build_plan(cp, sources, assets, permissions, stamp(), posts)
    for *proposal, post_id in proposals:
        aid = uid("asn")
        c.execute("INSERT INTO assignments VALUES (?,?,?,?,?,?,?,?)",
                  (aid, rid, cid, *proposal))
        if post_id:
            c.execute("INSERT INTO story_links VALUES (?,?)", (aid, post_id))
    for position, step in enumerate(steps, 1):
        name, status, evidence = step
        c.execute("INSERT INTO steps VALUES (?,?,?,?,?)", (rid, position, name, status, dump(evidence)))
    issues = plan["blockers"]
    c.execute("UPDATE runs SET output=?,status=? WHERE id=?",
              (dump(plan), "Blocked" if issues else "Completed", rid))
    state(c,cid,"Awaiting Approval")
    emit(c,"plan","Plan requires changes" if issues else f"Plan ready · {len(proposals)} proposed publications",cid,severity="warning" if issues else "success")
    return cp, plan

def assignments(c, rid):
    return rows(c,"""SELECT assignments.*,accounts.handle,accounts.name account,accounts.market,assets.name asset
        FROM assignments JOIN accounts ON accounts.id=account_id JOIN assets ON assets.id=asset_id
        WHERE run_id=? ORDER BY scheduled""",(rid,))

def validate_plan(c, cp, run):
    if not run or run["status"]!="Completed" or run["output"].get("blockers"):
        raise Rejected("Generate a valid plan before continuing.")
    records=assignments(c,run["id"])
    if not records or len(records) != run["output"].get("count"):
        raise Rejected("The proposed publications no longer match the plan.")
    fixed = cp["options"].get("production", 0) + cp["options"].get("reserve", 0)
    cost = fixed + sum(r["fee"] for r in records)
    if cost > cp["budget"] or cost != run["output"].get("committed"):
        raise Rejected("The proposed fees no longer match the plan budget.")
    for record in records:
        account=one(c,"SELECT * FROM accounts WHERE id=?",(record["account_id"],))
        asset=one(c,"SELECT * FROM assets WHERE id=?",(record["asset_id"],))
        issue=check_permission(c,account) or asset_issue(asset,cp,max(record["scheduled"],stamp()))
        if editorial(cp) and record["fee"]!=0:
            issue="Unpaid editorial publications must have zero creator compensation."
        if issue:
            raise Rejected(f"@{account['handle']}: {issue}. Regenerate the plan after resolving it.")

def enqueue(c,cp,run,immediate=False):
    if one(c, "SELECT id FROM story_posts WHERE campaign_id=?", (cp["id"],)):
        immediate = False
    for i,item in enumerate(assignments(c,run["id"])):
        due=stamp(2+i*2) if immediate else item["scheduled"]
        c.execute("INSERT OR IGNORE INTO jobs(id,assignment_id,campaign_id,state,due,updated) VALUES (?,?,?,?,?,?)",
                  (uid("job"),item["id"],cp["id"],"Queued" if immediate else "Scheduled",due,stamp()))
    if immediate:
        pending=rows(c,"SELECT id FROM jobs WHERE campaign_id=? AND state='Scheduled' ORDER BY due",(cp["id"],))
        for i,item in enumerate(pending):
            c.execute("UPDATE jobs SET state='Queued',due=?,updated=? WHERE id=?",(stamp(2+i*2),stamp(),item["id"]))

def transition(c, cp, action, data):
    cid, current = cp["id"], cp["state"]
    if cp["archived"]:
        raise Rejected("This campaign is archived.")
    run = last_run(c, cid)
    if "run_id" in data and data["run_id"] != (run["id"] if run else None):
        raise Rejected("The plan changed. Review the latest version before continuing.")
    approval = one(c, "SELECT * FROM approvals WHERE run_id=? ORDER BY created DESC LIMIT 1",
                   (run["id"],)) if run else None
    commands = lifecycle(cp, run, [approval] if approval else [])["actions"]
    if action not in commands or action == "edit":
        raise Rejected(f"{action.replace('-', ' ').capitalize()} is unavailable while this campaign is {current.lower()}.")
    if action == "generate-plan":
        queue_plan(c, cp)
        return
    if action == "request-approval":
        validate_plan(c, cp, run)
        c.execute("INSERT INTO approvals VALUES (?,?,?,?,?,?,?)",(uid("apr"),cid,run["id"],"Pending",stamp(),None,None))
    elif action == "approve":
        validate_plan(c,cp,run)
        c.execute("UPDATE approvals SET status='Approved',reviewed=?,reviewer='Workspace operator' WHERE id=?",(stamp(),approval["id"]))
        state(c,cid,"Approved")
    elif action in ("start", "schedule"):
        if cp["environment"]=="live" and (data.get("confirm")!="PUBLISH LIVE" or os.getenv("META_LIVE_ENABLED")!="1"):
            raise Rejected("Live publishing requires explicit confirmation and META_LIVE_ENABLED=1.")
        if cp["ends"] and cp["ends"] < stamp():
            raise Rejected("The campaign publication window has ended.")
        if setting(c,"emergency")=="1":
            raise Rejected("Emergency publishing stop is active.")
        validate_plan(c,cp,run)
        enqueue(c,cp,run,action=="start" and cp["environment"]=="simulation" and (not cp["starts"] or cp["starts"]<=stamp()))
        state(c,cid,"Running" if action=="start" else "Scheduled")
    elif action == "pause":
        state(c,cid,"Paused")
    elif action == "resume":
        state(c,cid,"Running")
    elif action == "cancel":
        state(c,cid,"Cancelled")
        c.execute("UPDATE approvals SET status='Cancelled' WHERE campaign_id=? AND status='Pending'",(cid,))
        c.execute("UPDATE jobs SET state='Cancelled',updated=? WHERE campaign_id=? AND state IN ('Scheduled','Queued','Retry scheduled')",(stamp(),cid))
    elif action == "archive":
        c.execute("UPDATE campaigns SET archived=1,updated=? WHERE id=?",(stamp(),cid))
    else:
        raise Rejected(f"{action.replace('-', ' ').capitalize()} is unavailable while this campaign is {current.lower()}.")
    emit(c,action,{"request-approval":"Campaign approval requested","approve":"Campaign plan approved","start":"Campaign execution started","cancel":"Campaign cancelled","pause":"Campaign paused","resume":"Campaign resumed","schedule":"Publications scheduled","archive":"Campaign archived"}[action],cid)

def simulate(c,job):
    external=job["external_id"] or "sim-media-"+job["id"]
    pending=int(setting(c,"failure_count","0"))
    if pending and not job["external_id"]:
        set_setting(c,"failure_count",pending-1)
        scenario=setting(c,"failure_kind","transient")
        if scenario=="expired":
            return "Blocked",None,"Simulated authorisation expired",{}
        if scenario=="format":
            return "Blocked",None,"Simulated provider format unavailable",{}
        if scenario=="timeout":
            return "Retry scheduled",external,"Simulated timeout after provider acceptance. Verification queued.",{}
        return "Retry scheduled",None,"Simulated transient provider failure",{}
    digest=int.from_bytes(hashlib.sha256(job["id"].encode()).digest()[:4],"big")
    impressions=9000+digest % 39000
    return "Verified",external,None,{"impressions":impressions,"reach":impressions*74//100,"engagements":impressions*(29+digest%36)//1000}

def settle(c,job,status,external,error,metrics,diagnostics=None):
    if status=="Retry scheduled" and campaign(c,job["campaign_id"])["state"]=="Cancelled":
        status="Cancelled"
    due=stamp(min(60,2**min(job["attempt"],5)*2)) if status=="Retry scheduled" else job["due"]
    if status=="Retry scheduled" and job["attempt"]>=4:
        status="Failed"
    c.execute("UPDATE jobs SET state=?,due=?,external_id=?,error=?,lease=NULL,updated=? WHERE id=?",
              (status,due,external,error,stamp(),job["id"]))
    c.execute("UPDATE attempts SET completed=?,result=?,error=?,diagnostics=COALESCE(?,diagnostics) WHERE job_id=? AND number=?",
              (stamp(),status,error,dump(diagnostics) if diagnostics else None,job["id"],job["attempt"]))
    for name,value in metrics.items():
        c.execute("INSERT OR IGNORE INTO metrics VALUES (?,?,?,?,?)",(job["id"],name,value,job["environment"],stamp()))
    description=f"Publication verified · @{job['handle']}" if status=="Verified" else f"{status} · @{job['handle']}: {error or 'See job details'}"
    emit(c,"publish" if status=="Verified" else "job",description,job["campaign_id"],job["id"],"success" if status=="Verified" else "warning")
    finalize(c,job["campaign_id"])

def finalize(c, cid):
    if not one(c,"SELECT id FROM jobs WHERE campaign_id=?",(cid,)):
        return
    if not one(c,"SELECT id FROM jobs WHERE campaign_id=? AND state NOT IN ('Verified','Failed','Blocked','Cancelled','Unknown outcome')",(cid,)):
        failures=one(c,"SELECT COUNT(*) n FROM jobs WHERE campaign_id=? AND state<>'Verified'",(cid,))["n"]
        cp=campaign(c,cid)
        if cp["state"] in ("Running","Scheduled","Paused"):
            if not one(c,"SELECT id FROM jobs WHERE campaign_id=? AND state!='Cancelled'",(cid,)):
                state(c,cid,"Cancelled")
                emit(c,"campaign","All publication jobs cancelled",cid)
                return
            state(c,cid,"Failed" if failures else "Completed")
            emit(c,"campaign","Campaign completed with exceptions" if failures else "Campaign completed",cid)
