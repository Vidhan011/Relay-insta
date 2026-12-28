import csv
import io
import os
import re
import secrets
import time
from collections import defaultdict, deque
from threading import Lock
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()

from flask import redirect, Flask, abort, jsonify, render_template_string, request, send_from_directory, session
from werkzeug.exceptions import HTTPException

from . import media, meta, storyboard, graph, browser_runtime, browserless
from urllib.parse import urlparse
from .db import MEDIA, ROOT, db, dump, emit, load, now, one, rows, set_setting, setting, stamp, uid
from .seed import seed, seed_records
from .openapi import spec
from .lifecycle import lifecycle
from .workflow import Rejected, assignments, campaign, finalize, get_job_list, last_run, supersede_plan, transition, validate_plan

app=Flask(__name__,static_folder=None)
app.secret_key=os.getenv("RELAY_SESSION_KEY") or secrets.token_hex(32)
app.config.update(MAX_CONTENT_LENGTH=media.SIZE+256*1024, SESSION_COOKIE_HTTPONLY=True,
                  SESSION_COOKIE_SAMESITE="Lax",SESSION_COOKIE_SECURE=os.getenv("RELAY_SECURE_COOKIE")=="1")
API="/api/v1"
DIST=ROOT/"web/dist"
LIMIT_LOCK=Lock()
REQUESTS=defaultdict(deque)
OBJECTIVES=["Brand awareness","Product launch","Website traffic","Lead generation","Creator partnerships","Event promotion","Product education"]

def enforce_limit(category, maximum, window):
    if app.testing:
        return
    ip=request.remote_addr or "local"
    key=(category,ip)
    current=time.monotonic()
    with LIMIT_LOCK:
        if len(REQUESTS)>300 and key not in REQUESTS:
            for stale, entries in tuple(REQUESTS.items()):
                if not entries or entries[-1] < current-60:
                    del REQUESTS[stale]
        if len(REQUESTS)>2000 and key not in REQUESTS:
            raise Rejected("Request capacity reached. Retry in a minute.",429)
        hits=REQUESTS[key]
        while hits and hits[0]<=current-window:
            hits.popleft()
        if len(hits)>=maximum:
            raise Rejected("Too many requests. Please try again shortly.",429)
        hits.append(current)

@app.before_request
def authenticate():
    if request.method=="POST" and request.path==API+"/session":
        enforce_limit("login",10,60)
    elif request.path.startswith(API) and request.method in ("POST","PATCH","DELETE"):
        enforce_limit("mutation",60,60)
    if not request.path.startswith(API) or request.path in (API+"/health",API+"/session"):
        return
    if os.getenv("RELAY_ACCESS_PASSWORD") and not session.get("auth"):
        raise Rejected("Sign in to open the workspace.",401)
    if request.method not in ("GET","HEAD","OPTIONS") and request.headers.get("X-Relay-Action")!="1":
        raise Rejected("Missing action verification header.",403)

@app.after_request
def security(response):
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Referrer-Policy"]="no-referrer"
    response.headers["X-Frame-Options"]="DENY"
    if request.path.startswith(API):
        response.headers["Cache-Control"]="no-store"
    return response

@app.errorhandler(Rejected)
def reject(err):
    return jsonify(error=str(err)),err.code

@app.errorhandler(meta.ProviderError)
def provider_error(err):
    return jsonify(error=str(err)),502

@app.errorhandler(HTTPException)
def http_error(err):
    return jsonify(error=err.description),err.code

def body():
    data=request.get_json(silent=True)
    if not isinstance(data,dict):
        raise Rejected("Send a JSON object.",400)
    return data

def short(data,key,limit=150,default="",required=False):
    value=data.get(key,default)
    if not isinstance(value,str) or len(value)>limit or (required and not value.strip()):
        raise Rejected(key.replace("_"," ").capitalize()+" is missing or too long.",400)
    return value.strip()

def integer(data,key,default=0,cap=100_000_000_000):
    value=data.get(key,default)
    if type(value) is not int or not 0<=value<=cap:
        raise Rejected(key.capitalize()+" must be a non-negative integer.",400)
    return value

def id_list(data,key,cap=250):
    values=data.get(key,[])
    if not isinstance(values,list) or len(values)>cap or not all(isinstance(v,str) and len(v)<100 for v in values):
        raise Rejected("Invalid "+key+".",400)
    return list(dict.fromkeys(values))

def parse_date(value,end=False):
    if not value:
        return None
    try:
        dt=datetime.fromisoformat(value)
        if len(value)==10:
            dt=dt.replace(tzinfo=ZoneInfo("Asia/Kolkata"))
            if end:
                dt=dt.replace(hour=23,minute=59,second=59)
        if dt.tzinfo is None:
            raise ValueError()
        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    except ValueError:
        raise Rejected("Provide a valid date or timestamp with timezone.",400) from None

def environment():
    value=request.args.get("environment","simulation")
    if value not in ("simulation","live"):
        raise Rejected("Invalid environment.",400)
    return value

def pick(c,table,key):
    if table not in ("brands","accounts","assets","jobs","runs","groups"):
        raise RuntimeError("Unexpected entity")
    item=one(c,f"SELECT * FROM {table} WHERE id=?",(key,))
    if not item:
        raise Rejected("Record not found.",404)
    return item

@app.get(API+"/openapi.json")
def openapi():
    return spec(app,API)

@app.get(API+"/health")
def health():
    return {"status":"ok"}

@app.get(API+"/operations/status")
def operations_status():
    from .db import DATA
    snapshots=sorted((DATA/'snapshots').glob('????-??-??.sqlite'))
    with db() as c:
        beat=setting(c,"heartbeat")
        return {"worker_online":bool(beat and beat>=stamp(-90)), "heartbeat":beat,
                "last_snapshot":snapshots[-1].stem if snapshots else None,
                "snapshots":len(snapshots),"live_publishing":os.getenv("META_LIVE_ENABLED")=="1",
                "unverified":one(c,"SELECT count(*) n FROM jobs j JOIN campaigns cp ON cp.id=j.campaign_id WHERE cp.environment='live' AND j.state='Unknown outcome'")['n']}

@app.route(API+"/session",methods=["GET","POST"])
def login():
    password=os.getenv("RELAY_ACCESS_PASSWORD")
    if request.method=="POST":
        if request.headers.get("X-Relay-Action")!="1":
            raise Rejected("Missing action verification header.",403)
        if password and not secrets.compare_digest(short(body(),"password",512).encode(),password.encode()):
            raise Rejected("Incorrect workspace password.",401)
        session["auth"]=True
    return {"authenticated":not password or bool(session.get("auth")),"role":"Workspace operator","demo":not bool(password)}

SUMMARY="""SELECT campaigns.*, brands.name brand,
  (SELECT COUNT(*) FROM (SELECT account_id FROM selections WHERE campaign_id=campaigns.id
    UNION SELECT account_id FROM story_posts WHERE campaign_id=campaigns.id)) account_count,
  (SELECT COUNT(*) FROM story_posts WHERE campaign_id=campaigns.id) story_count,
  (SELECT COUNT(*) FROM assignments WHERE run_id=latest.id AND latest.status!='Superseded') proposed,
  (SELECT COUNT(*) FROM jobs WHERE campaign_id=campaigns.id AND state IN ('Blocked','Unknown outcome','Failed')) exceptions,
  (SELECT MIN(due) FROM jobs WHERE campaign_id=campaigns.id AND state IN ('Scheduled','Queued','Retry scheduled')) next_due,
  latest.status plan_status,
  (SELECT COUNT(*) FROM jobs WHERE jobs.campaign_id=campaigns.id) jobs,
  (SELECT COUNT(*) FROM jobs WHERE jobs.campaign_id=campaigns.id AND jobs.state='Verified') published,
  (SELECT COALESCE(SUM(fee),0) FROM jobs JOIN assignments ON assignments.id=assignment_id WHERE jobs.campaign_id=campaigns.id AND jobs.state='Verified') spend
  FROM campaigns JOIN brands ON brands.id=brand_id
  LEFT JOIN runs latest ON latest.id=(SELECT id FROM runs WHERE campaign_id=campaigns.id ORDER BY version DESC LIMIT 1)"""

def campaign_rows(c,env):
    return rows(c,SUMMARY+" WHERE campaigns.environment=? AND campaigns.archived=0 ORDER BY CASE state WHEN 'Running' THEN 0 WHEN 'Scheduled' THEN 1 WHEN 'Awaiting Approval' THEN 2 ELSE 3 END, updated DESC",(env,))

def campaign_input(c,data,cid=None):
    old=campaign(c,cid) if cid else None
    if old and "edit" not in lifecycle(old, None, [])["actions"]:
        raise Rejected("Only campaigns awaiting approval or in draft can be edited.")
    if cid:
        previous_accounts=[r["account_id"] for r in rows(c,"SELECT account_id FROM selections WHERE campaign_id=?",(cid,))]
        previous_assets=[r["asset_id"] for r in rows(c,"SELECT asset_id FROM campaign_assets WHERE campaign_id=?",(cid,))]
        submitted=data.get("options",{})
        if not isinstance(submitted,dict):
            raise Rejected("Invalid campaign details.",400)
        settings={**old["options"],**submitted}
        if data.get("asset_ids",previous_assets)!=previous_assets and "rights_confirmed" not in submitted:
            settings["rights_confirmed"]=False
        if data.get("account_ids",previous_accounts)!=previous_accounts and "editorial_confirmed" not in submitted:
            settings["editorial_confirmed"]=False
        data={**old,"account_ids":previous_accounts,"asset_ids":previous_assets,**data,"options":settings}
    name=short(data,"name",100,required=True)
    brand=pick(c,"brands",short(data,"brand_id",100,required=True))
    if old and old["brand_id"] != brand["id"] and one(c, "SELECT id FROM story_posts WHERE campaign_id=?", (cid,)):
        raise Rejected("Remove storyboard posts before changing brands.")
    objective=short(data,"objective",100,required=True)
    if objective not in OBJECTIVES:
        raise Rejected("Select a campaign objective.",400)
    env=short(data,"environment",24,"simulation")
    if env not in ("simulation","live") or (old and env!=old["environment"]):
        raise Rejected("Invalid or immutable campaign environment.",400)
    brief=short(data,"brief",6000,required=True)
    audience=data.get("audience",{})
    options=data.get("options",{})
    if not isinstance(audience,dict) or not isinstance(options,dict):
        raise Rejected("Invalid campaign details.",400)
    audience={key:id_list(audience,key,35) for key in ("markets","languages","interests","countries","states","categories","age_ranges")}
    manual_fee=integer(options,"creator_fee") if options.get("creator_fee") is not None else None
    publication_type=short(options,"publication_type",24,"sponsored")
    if publication_type not in ("sponsored","unpaid_editorial"):
        raise Rejected("Choose Sponsored / commercial or Unpaid editorial.",400)
    options={**{key:short(options,key,2000) for key in ("product","messaging","cta","landing","guidelines","prohibited","required_disclosure","review_deadline")},
             **{key:integer(options,key) for key in ("production","reserve")},"creator_fee":manual_fee,"publication_type":publication_type}
    for key in ("rights_confirmed","editorial_confirmed","partnership_required","partnership_confirmed"):
        if type(data.get("options",{}).get(key,False)) is not bool:
            raise Rejected("Invalid "+key.replace("_"," ")+".",400)
        options[key]=data.get("options",{}).get(key,False)
    currency=short(data,"currency",3,"INR").upper()
    if currency not in ("INR","USD","EUR","GBP","AUD","CAD","SGD","AED"):
        raise Rejected("Select a supported two-decimal ISO currency.",400)
    account_ids=id_list(data,"account_ids")
    asset_ids=id_list(data,"asset_ids",100)
    for account_id in account_ids:
        if pick(c,"accounts",account_id)["environment"]!=env:
            raise Rejected("Selected account is in another environment.",400)
    for asset_id in asset_ids:
        ab=pick(c,"assets",asset_id)["brand_id"]
        if ab and ab!=brand["id"]:
            raise Rejected("Selected asset belongs to another brand.",400)
    starts=parse_date(short(data,"starts",40) if data.get("starts") else "")
    ends=parse_date(short(data,"ends",40) if data.get("ends") else "",end=True)
    if starts and ends and starts>=ends:
        raise Rejected("Campaign end must follow its start.",400)
    values=(brand["id"],env,name,objective,brief,dump(audience),integer(data,"budget"),currency,starts,ends,"Draft",dump(options))
    if cid:
        c.execute("UPDATE campaigns SET brand_id=?,environment=?,name=?,objective=?,brief=?,audience=?,budget=?,currency=?,starts=?,ends=?,state=?,options=?,updated=? WHERE id=?",(*values,stamp(),cid))
        c.execute("DELETE FROM selections WHERE campaign_id=?",(cid,))
        c.execute("DELETE FROM campaign_assets WHERE campaign_id=?",(cid,))
        supersede_plan(c,cid)
    else:
        sequence=int(setting(c,"sequence","245"))+1
        set_setting(c,"sequence",sequence)
        cid=f"RLY-{sequence:03}"
        c.execute("INSERT INTO campaigns VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(cid,*values,0,stamp(),stamp()))
    c.executemany("INSERT INTO selections VALUES (?,?)",[(cid,key) for key in account_ids])
    c.executemany("INSERT INTO campaign_assets VALUES (?,?)",[(cid,key) for key in asset_ids])
    emit(c,"campaign","Campaign updated" if old else "Draft campaign created",cid)
    return campaign(c,cid)

@app.route(API+"/campaigns",methods=["GET","POST"])
def campaigns():
    if request.method=="GET":
        with db() as c:
            return jsonify(campaign_rows(c,environment()))
    with db(True) as c:
        return jsonify(campaign_input(c,body())),201

@app.route(API+"/campaigns/<cid>",methods=["GET","PATCH"])
def campaign_detail(cid):
    if request.method=="PATCH":
        with db(True) as c:
            return campaign_input(c,body(),cid)
    with db() as c:
        c.execute("BEGIN")
        item=campaign(c,cid)
        run=last_run(c,cid)
        item.update(run=run,
                    account_ids=[r["account_id"] for r in rows(c,"SELECT account_id FROM selections WHERE campaign_id=?",(cid,))],
                    assets=rows(c,"SELECT assets.* FROM assets JOIN campaign_assets ON asset_id=id WHERE campaign_id=?",(cid,)),
                    assignments=assignments(c,run["id"]) if run and run["status"] != "Superseded" else [],
                    approvals=rows(c,"SELECT * FROM approvals WHERE campaign_id=? ORDER BY created DESC",(cid,)),
                    jobs=get_job_list(c,cid,item["environment"]),events=recent(c,item["environment"],cid))
        item["story"] = storyboard.snapshot(c, item)
        item["workflow"] = lifecycle(item, run, item["approvals"])
        return item

@app.post(API+"/campaigns/<cid>/story")
def story_action(cid):
    return storyboard.change(cid, body(), short, parse_date)


@app.post(API+"/campaigns/<cid>/<action>")
def campaign_action(cid,action):
    data=body()
    with db(True) as c:
        cp=campaign(c,cid)
        if action=="simulate-branch":
            return storyboard.simulate_branch(c, cp, short(data, "job_id", required=True))
        if action=="duplicate":
            cp["name"]=(cp["name"][:90]+" · Copy").strip()
            cp["account_ids"]=[r["account_id"] for r in rows(c,"SELECT account_id FROM selections WHERE campaign_id=?",(cid,))]
            cp["asset_ids"]=[r["asset_id"] for r in rows(c,"SELECT asset_id FROM campaign_assets WHERE campaign_id=?",(cid,))]
            cp["starts"]=cp["ends"]=None
            return campaign_input(c,cp),201
        transition(c,cp,action,data)
        return campaign(c,cid)

@app.get(API+"/campaigns/<cid>/plans")
def plan_history(cid):
    with db() as c:
        campaign(c,cid)
        return jsonify(rows(c,"SELECT * FROM runs WHERE campaign_id=? ORDER BY version DESC",(cid,)))

@app.route(API+"/brands",methods=["GET","POST"])
def brands():
    with db(request.method=="POST") as c:
        if request.method=="GET":
            return jsonify(rows(c,"SELECT *, (SELECT COUNT(*) FROM campaigns WHERE brand_id=brands.id AND archived=0) campaigns FROM brands ORDER BY name"))
        data=body()
        title=short(data,"name",100,required=True)
        if one(c,"SELECT id FROM brands WHERE name=? COLLATE NOCASE",(title,)):
            raise Rejected("That brand already exists.")
        bid=uid("brand")
        c.execute("INSERT INTO brands VALUES (?,?,?,?)",(bid,title,short(data,"guidelines",3000),stamp()))
        emit(c,"brand",f"Brand added · {title}")
        return pick(c,"brands",bid),201

@app.get(API+"/accounts")
def account_list():
    with db() as c:
        return jsonify(rows(c,"""SELECT accounts.status,accounts.*,connections.refreshed FROM accounts LEFT JOIN connections ON account_id=accounts.id
            WHERE environment=? AND accounts.status<>'Archived' ORDER BY name""",(environment(),)))

@app.route(API+"/accounts/<aid>",methods=["GET","PATCH"])
def account_detail(aid):
    with db(request.method=="PATCH") as c:
        item=pick(c,"accounts",aid)
        if request.method=="PATCH":
            data=body()
            category=short(data,"category",60,item["category"])
            status=short(data,"status",30,item["status"])
            if status!=item["status"] and status!="Archived":
                raise Rejected("Only archiving is supported by this action.")
            c.execute("UPDATE accounts SET category=?,status=? WHERE id=?",(category,status,aid))
            emit(c,"integration" if item["environment"]=="live" else "account",f"Account updated · @{item['handle']}")
            item=pick(c,"accounts",aid)
        connection=one(c,"SELECT refreshed FROM connections WHERE account_id=?",(aid,))
        if connection:
            item["connected"]=True
            item["refreshed"]=connection["refreshed"]
        item["assignments"]=rows(c,"SELECT campaigns.id,campaigns.name,campaigns.state FROM campaigns JOIN selections ON campaign_id=campaigns.id WHERE account_id=?",(aid,))
        return item

@app.get(API+"/accounts/<aid>/insights")
def account_insights(aid):
    with db() as c:
        item=pick(c,"accounts",aid)
        return {"source":item["environment"],"followers":item["followers"],"observed_reach":item["reach"] if item["environment"]=="simulation" else None}

@app.post(API+"/accounts/<aid>/<action>")
def account_action(aid,action):
    with db() as c:
        item=pick(c,"accounts",aid)
        connection=one(c,"SELECT * FROM connections WHERE account_id=?",(aid,))
    if action=="sync" and item["environment"]=="live":
        if not connection or not connection["token"]:
            raise Rejected("Connect the account first.")
        info=meta.account_profile(item,connection)
        with db(True) as c:
            c.execute("UPDATE accounts SET followers=?,handle=? WHERE id=?",(info.get("followers_count",item["followers"]),info.get("username",item["handle"]),aid))
    elif action=="disconnect":
        with db(True) as c:
            c.execute("DELETE FROM connections WHERE account_id=?",(aid,))
            c.execute("UPDATE accounts SET status='Disconnected' WHERE id=?",(aid,))
            emit(c,"integration" if item["environment"]=="live" else "account",f"Account disconnected · @{item['handle']}")
    else:
        raise Rejected("This action is unavailable for the account.")
    return {"ok":True}

@app.route(API+"/account-groups",methods=["GET","POST"])
def groups():
    with db(request.method=="POST") as c:
        if request.method=="POST":
            data=body()
            name=short(data,"name",100,required=True)
            accounts=id_list(data,"account_ids")
            if not accounts:
                raise Rejected("Select at least one account.")
            if one(c,"SELECT id FROM groups WHERE name=? COLLATE NOCASE",(name,)):
                raise Rejected("A group with this name already exists.")
            gid=uid("group")
            c.execute("INSERT INTO groups VALUES (?,?,?)",(gid,name,stamp()))
            env=environment()
            for aid in accounts:
                if pick(c,"accounts",aid)["environment"]!=env:
                    raise Rejected("An account belongs to another environment.",400)
                c.execute("INSERT INTO group_members VALUES (?,?)",(gid,aid))
            emit(c,"integration" if env=="live" else "account",f"Creator group added · {name}")
        groups=rows(c,"""SELECT groups.*,COUNT(*) count,GROUP_CONCAT(accounts.id) members FROM groups JOIN group_members ON group_id=groups.id
                      JOIN accounts ON accounts.id=account_id WHERE environment=? AND status<>'Archived' GROUP BY groups.id ORDER BY groups.name""",(environment(),))
        for group in groups:
            group["members"]=group["members"].split(",")
        return jsonify(groups)

@app.get(API+"/assets")
def assets():
    with db() as c:
        return jsonify(rows(c,"SELECT assets.*,brands.name brand FROM assets LEFT JOIN brands ON brands.id=brand_id WHERE status<>'Archived' ORDER BY created DESC,id DESC"))

def creative_terms(data, existing=None):
    current=existing or {}
    expiry=short(data,"rights_until",10,current.get("rights_until") or "") or None
    basis=short(data,"rights_basis",24,current.get("rights_basis","licensed" if expiry else "unspecified"))
    mode=short(data,"disclosure_mode",24,current.get("disclosure_mode","required"))
    disclosure=short(data,"disclosure",250,current.get("disclosure",""))
    if basis not in ("unspecified","owned","licensed"):
        raise Rejected("Choose a valid usage-rights basis.",400)
    if mode not in ("required","not_applicable"):
        raise Rejected("Choose a valid sponsorship disclosure setting.",400)
    if expiry:
        try:
            if date.fromisoformat(expiry).isoformat()!=expiry:
                raise ValueError()
        except ValueError:
            raise Rejected("Enter a valid usage-rights expiry date.",400) from None
    if basis=="licensed" and not expiry:
        raise Rejected("Enter an expiry date for licensed media.",400)
    if basis!="licensed" and expiry:
        raise Rejected("An expiry date applies only to licensed media.",400)
    if mode=="not_applicable" and disclosure:
        raise Rejected("Clear the sponsorship disclosure text to mark it not applicable.",400)
    return {"rights_basis":basis,"rights_until":expiry,"disclosure_mode":mode,"disclosure":disclosure}

def revise_creative_terms(c,asset,terms):
    if asset["status"]=="Archived":
        raise Rejected("Archived creatives cannot be edited.")
    if all(asset[key]==value for key,value in terms.items()):
        return
    if one(c,"""SELECT campaigns.id FROM campaigns JOIN
                (SELECT campaign_id,asset_id FROM campaign_assets UNION SELECT campaign_id,asset_id FROM story_posts)
                ON campaigns.id=campaign_id
                WHERE asset_id=? AND campaigns.state='Planning'""",(asset["id"],)):
        raise Rejected("Wait for planning to finish before editing this creative.")
    if one(c,"""SELECT campaigns.id FROM campaigns JOIN assignments ON campaigns.id=campaign_id
                WHERE asset_id=? AND campaigns.state IN ('Approved','Scheduled','Running','Paused')""",(asset["id"],)):
        raise Rejected("This creative is assigned to an approved or active campaign. Create a new creative version to edit its terms.")
    c.execute("""UPDATE assets SET rights_basis=?,rights_until=?,disclosure_mode=?,disclosure=?,status='Draft' WHERE id=?""",
              (terms["rights_basis"],terms["rights_until"],terms["disclosure_mode"],terms["disclosure"],asset["id"]))
    linked=rows(c,"""SELECT campaigns.id,campaigns.options FROM campaigns JOIN
                (SELECT campaign_id,asset_id FROM campaign_assets UNION SELECT campaign_id,asset_id FROM story_posts)
                ON campaigns.id=campaign_id
                    WHERE asset_id=? AND campaigns.state IN ('Draft','Awaiting Approval') AND campaigns.archived=0""",(asset["id"],))
    for item in linked:
        options=load(item["options"])
        options["rights_confirmed"]=False
        c.execute("UPDATE campaigns SET options=?,state='Draft',updated=? WHERE id=?",(dump(options),stamp(),item["id"]))
        supersede_plan(c,item["id"])
    emit(c,"asset",f"Creative rights and disclosure updated · {asset['name']}")

@app.post(API+"/assets/upload")
def upload():
    file=request.files.get("file")
    if not file:
        raise Rejected("Attach a creative file.",400)
    form=request.form
    with db(True) as c:
        bid=short(form,"brand_id",100) or None
        if bid:
            pick(c,"brands",bid)
        terms=creative_terms(form)
        return media.insert_asset(c,file.read(media.SIZE+1),bid,short(form,"name",120,Path(file.filename or "Creative").stem[:120],True),
                                  short(form,"caption",2200),terms["disclosure"],terms["rights_until"],
                                  rights_basis=terms["rights_basis"],disclosure_mode=terms["disclosure_mode"]),201

@app.route(API+"/assets/<aid>",methods=["GET","PATCH"])
def asset_profile(aid):
    with db(request.method=="PATCH") as c:
        asset=pick(c,"assets",aid)
        if request.method=="PATCH":
            revise_creative_terms(c,asset,creative_terms(body(),asset))
            asset=pick(c,"assets",aid)
        asset["versions"]=rows(c,"SELECT id,name,status FROM assets WHERE id=? OR version_of=?",(asset["version_of"] or aid,asset["version_of"] or aid))
        asset["assignments"]=rows(c,"SELECT DISTINCT campaigns.id,campaigns.name FROM campaigns JOIN campaign_assets ON campaign_id=campaigns.id WHERE asset_id=?",(aid,))
        return asset

@app.post(API+"/assets/<aid>/<action>")
def asset_action(aid,action):
    data=body()
    with db(True) as c:
        item=pick(c,"assets",aid)
        if action=="approve" and item["status"]=="Draft":
            if item["media_type"]!="application/pdf":
                if item["disclosure_mode"]=="required" and not item["disclosure"]:
                    raise Rejected("Add a sponsorship disclosure before approval.")
                if item["disclosure_mode"]=="not_applicable" and item["rights_basis"]!="owned":
                    raise Rejected("Choose Owned media · perpetual before approving an unpaid editorial creative.")
            c.execute("UPDATE assets SET status='Approved' WHERE id=?",(aid,))
            emit(c,"approval",f"Creative approved · {item['name']}")
        elif action=="archive" and item["status"]!="Archived":
            if one(c,"""SELECT assignments.id FROM assignments JOIN campaigns ON campaigns.id=campaign_id
                    WHERE asset_id=? AND campaigns.state IN ('Approved','Scheduled','Running','Paused')""",(aid,)):
                raise Rejected("This creative is assigned to an active campaign.")
            c.execute("UPDATE assets SET status='Archived' WHERE id=?",(aid,))
        elif action in ("versions","duplicate"):
            terms=creative_terms(data,item)
            return media.insert_asset(c,(MEDIA/item["file"]).read_bytes(),item["brand_id"],short(data,"name",120,item["name"]+" · New version"),
                                      short(data,"caption",2200,item["caption"]),terms["disclosure"],terms["rights_until"],aid,
                                      rights_basis=terms["rights_basis"],disclosure_mode=terms["disclosure_mode"]),201
        elif action=="transform":
            return media.transform(c,item,short(data,"aspect",10)),201
        else:
            raise Rejected("This action is unavailable for the creative.")
        return pick(c,"assets",aid)

def serve_media(asset,public=False):
    attachment=asset["media_type"]=="application/pdf" or request.args.get("download")=="1"
    response=send_from_directory(MEDIA,asset["file"],mimetype=asset["media_type"],as_attachment=attachment)
    response.headers["Content-Security-Policy"]="default-src 'none'; sandbox"
    return response

@app.get("/meta-media/<token>")
def graph_photo(token):
    from itsdangerous import BadData
    if not graph.enabled() or os.getenv("META_LIVE_ENABLED")!="1":
        abort(404)
    try:
        aid=graph.media_signer().loads(token,max_age=900)
    except BadData:
        abort(404)
    with db() as c:
        asset=one(c,"SELECT * FROM assets WHERE id=? AND status='Approved' AND media_type='image/jpeg'",(aid,))
    if not asset:
        abort(404)
    response=serve_media(asset,True)
    response.headers["Cache-Control"]="private, no-store"
    return response

@app.get(API+"/assets/<aid>/file")
def asset_file(aid):
    with db() as c:
        return serve_media(pick(c,"assets",aid))

def recent(c,env,cid=None,limit=70):
    return rows(c,"""SELECT events.*,campaigns.name campaign FROM events LEFT JOIN campaigns ON campaigns.id=campaign_id
        WHERE (campaigns.environment=? OR (campaign_id IS NULL AND ((?='simulation' AND kind<>'integration') OR (?='live' AND kind='integration'))))
        AND (? IS NULL OR campaign_id=?) ORDER BY events.id DESC LIMIT ?""",(env,env,env,cid,cid,limit))

@app.get(API+"/execution/events")
def events():
    with db() as c:
        return jsonify(recent(c,environment(),request.args.get("campaign"),500))

@app.get(API+"/jobs")
def jobs():
    with db() as c:
        return jsonify(get_job_list(c,request.args.get("campaign"),environment()))

def live_retry_allowed(job,cp):
    return (cp["environment"]=="live" and cp["state"] in ("Failed","Running")
            and job["state"]=="Failed" and not job["publish_started"]
            and not job["external_id"])

@app.get(API+"/jobs/<jid>")
def job_detail(jid):
    with db() as c:
        job=pick(c,"jobs",jid)
        cp=campaign(c,job["campaign_id"])
        job["environment"]=cp["environment"]
        job["can_retry"]=live_retry_allowed(job,cp) if cp["environment"]=="live" else job["state"]=="Failed" and cp["state"] in ("Failed","Running")
        job["attempts"]=rows(c,"SELECT * FROM attempts WHERE job_id=? ORDER BY number DESC",(jid,))
        for attempt in job["attempts"]:
            attempt["diagnostics"]=load(attempt["diagnostics"]) if attempt["diagnostics"] else None
        return job

@app.post(API+"/jobs/<jid>/<action>")
def job_action(jid,action):
    with db(True) as c:
        job=pick(c,"jobs",jid)
        cp=campaign(c,job["campaign_id"])
        if action=="retry" and job["state"]=="Failed" and cp["state"] in ("Failed","Running"):
            if cp["environment"]=="live":
                if not live_retry_allowed(job,cp):
                    raise Rejected("Check the publication in Instagram before retrying. A container, publish attempt, or external post is already recorded.")
                if body().get("confirm")!="PUBLISH LIVE" or os.getenv("META_LIVE_ENABLED")!="1":
                    raise Rejected("Live retry requires PUBLISH LIVE confirmation and live publishing enabled.")
                if cp["archived"] or (cp["ends"] and cp["ends"]<stamp()):
                    raise Rejected("The live campaign is archived or its publication window has ended.")
                if setting(c,"emergency")=="1" or setting(c,"worker_paused")=="1":
                    raise Rejected("Publishing is stopped or paused.")
                run=last_run(c,cp["id"])
                validate_plan(c,cp,run)
                if not one(c,"""SELECT approvals.id FROM approvals JOIN assignments ON assignments.run_id=approvals.run_id
                               WHERE approvals.status='Approved' AND assignments.id=? AND approvals.run_id=?""",
                           (job["assignment_id"],run["id"])):
                    raise Rejected("The publication must belong to the campaign’s approved plan.")
            c.execute("UPDATE campaigns SET state='Running' WHERE id=?",(cp["id"],))
            c.execute("UPDATE jobs SET state='Queued',due=?,updated=? WHERE id=?",(stamp(2),stamp(),jid))
        elif action=="cancel" and job["state"] in ("Queued","Scheduled","Retry scheduled"):
            c.execute("UPDATE jobs SET state='Cancelled',updated=? WHERE id=?",(stamp(),jid))
            finalize(c,cp["id"])
        else:
            raise Rejected("This job cannot be retried or cancelled in its current state.")
        emit(c,"job","Job "+("queued again" if action=="retry" else "cancelled"),cp["id"],jid)
        return pick(c,"jobs",jid)

@app.get(API+"/agent-runs")
def runs():
    with db() as c:
        return jsonify(rows(c,"SELECT runs.id,campaign_id,campaigns.name campaign,version,status,runs.created FROM runs JOIN campaigns ON campaigns.id=campaign_id WHERE environment=? ORDER BY runs.created DESC",(environment(),)))

@app.get(API+"/agent-runs/<rid>")
@app.get(API+"/agent-runs/<rid>/events")
def run_detail(rid):
    with db() as c:
        run=pick(c,"runs",rid)
        run["output"]=load(run["output"])
        run["input"]=load(run["input"])
        run["steps"]=[{**step,"output":load(step["output"])} for step in rows(c,"SELECT * FROM steps WHERE run_id=? ORDER BY position",(rid,))]
        return run

@app.post(API+"/assistant/query")
def assist():
    data=body()
    with db() as c:
        c.execute("BEGIN")
        cp = campaign(c, short(data, "campaign_id"))
        run = last_run(c, cp["id"])
        approvals = rows(c, "SELECT * FROM approvals WHERE campaign_id=? ORDER BY created DESC", (cp["id"],))
        guidance = lifecycle(cp, run, approvals)["guidance"]
        query = short(data, "query", 500, required=True).lower()
        if any(term in query for term in ("next", "status", "what should", "approv", "block", "missing")):
            blockers = run["output"].get("blockers", []) if run and run["status"] == "Blocked" else []
            return {"answer": " ".join([guidance, *blockers])}
        if any(term in query for term in ("result", "reach", "impressions")):
            stats = analytics(c, cp["environment"], cp["id"], 90)
            return {"answer": f"Last 90 days · {cp['environment']} · {stats['published']} verified publications, "
                    f"{stats['metrics'].get('reach', 'unavailable')} reach, "
                    f"{stats['metrics'].get('impressions', 'unavailable')} impressions."}
        if any(term in query for term in ("fail", "job", "publish", "retry")):
            jobs = get_job_list(c, cp["id"], cp["environment"])
            exceptions = [f"@{j['handle']}: {j['state']} — {j['error'] or 'See job'}" for j in jobs
                          if j["state"] in ("Failed", "Blocked", "Unknown outcome", "Retry scheduled")]
            return {"answer": "\n".join(exceptions) if exceptions else
                    f"{sum(j['state']=='Verified' for j in jobs)} verified publications. {guidance}"}
        if not run or run["status"] in ("Queued", "Superseded"):
            return {"answer": guidance}
        if "budget" in query:
            return {"answer":f"Remaining plan budget: {cp['currency']} {run['output']['remaining']/100:,.2f}."}
        if any(term in query for term in ("creator", "account", "excluded", "match")):
            matching = next((s["output"] for s in run["steps"] if s["agent"] == "Creator Matching"), {})
            reasons = [f"{r['account']}: {r['reason']}" for r in matching.get("exclusions", [])]
            return {"answer": " ".join([f"{run['output'].get('count', 0)} assignments. "
                                        "Ranking uses market fit, language fit and reach.", *reasons])}
        return {"answer": guidance}

@app.get(API+"/approvals")
def approval_list():
    with db() as c:
        return jsonify(rows(c,"SELECT approvals.*,name campaign FROM approvals JOIN campaigns ON campaigns.id=campaign_id WHERE environment=? ORDER BY approvals.created DESC",(environment(),)))

def analytics(c,env,cid=None,days=30):
    cutoff=(now().astimezone(ZoneInfo("Asia/Kolkata")).date()-timedelta(days=days-1)).isoformat()
    args=(env,cid,cid)
    totals=rows(c,"""SELECT metrics.name,SUM(value) value FROM metrics JOIN jobs ON jobs.id=job_id JOIN campaigns ON campaigns.id=jobs.campaign_id
        WHERE environment=? AND (? IS NULL OR campaigns.id=?) AND date(observed,'+05:30')>=? GROUP BY metrics.name""",(*args,cutoff))
    series=rows(c,"""SELECT date(observed,'+05:30') day,metrics.name,SUM(value) value FROM metrics JOIN jobs ON jobs.id=job_id JOIN campaigns ON campaigns.id=jobs.campaign_id
        WHERE environment=? AND (? IS NULL OR campaigns.id=?) AND date(observed,'+05:30')>=? GROUP BY day,metrics.name ORDER BY day""",(*args,cutoff))
    status=rows(c,"SELECT jobs.state,COUNT(*) value FROM jobs JOIN campaigns ON campaigns.id=jobs.campaign_id WHERE environment=? AND (? IS NULL OR campaigns.id=?) GROUP BY jobs.state",args)
    status={r["state"]:r["value"] for r in status}
    published=one(c,"""SELECT COUNT(*) count FROM jobs JOIN campaigns ON campaigns.id=jobs.campaign_id
        WHERE environment=? AND (? IS NULL OR campaigns.id=?) AND jobs.state='Verified' AND date(jobs.updated,'+05:30')>=?""",(*args,cutoff))["count"]
    spend=rows(c,"""SELECT currency,SUM(fee) value FROM jobs JOIN campaigns ON campaigns.id=jobs.campaign_id JOIN assignments ON assignments.id=assignment_id
        WHERE environment=? AND (? IS NULL OR campaigns.id=?) AND jobs.state='Verified' AND date(jobs.updated,'+05:30')>=? GROUP BY currency""",(*args,cutoff))
    network=rows(c,"SELECT status,COUNT(*) value FROM accounts WHERE environment=? AND status<>'Archived' GROUP BY status",(env,))
    network={r["status"]:r["value"] for r in network}
    pending=one(c,"SELECT COUNT(*) n FROM approvals JOIN campaigns ON campaigns.id=campaign_id WHERE environment=? AND status='Pending'",(env,))["n"]
    active=one(c,"SELECT COUNT(*) n FROM campaigns WHERE environment=? AND archived=0 AND state IN ('Approved','Scheduled','Running','Paused','Awaiting Approval')",(env,))["n"]
    heartbeat=setting(c,"heartbeat")
    return {"environment":env,"network":network,"metrics":{r["name"]:r["value"] for r in totals},"series":series,"jobs":status,
            "published":published,"scheduled":sum(status.get(k,0) for k in ("Scheduled","Queued","Retry scheduled","Processing")),
            "spend":spend,"active":active,"pending":pending,"heartbeat":heartbeat,"worker_online":heartbeat>=stamp(-9),"worker_paused":setting(c,"worker_paused")=="1",
            "emergency":setting(c,"emergency")=="1","campaigns":campaign_rows(c,env),"events":recent(c,env,cid,12),"days":days}

def period():
    try:
        days=int(request.args.get("days",30))
    except ValueError:
        raise Rejected("Invalid reporting period.",400) from None
    return max(1,min(days,90))

@app.get(API+"/analytics/overview")
def overview():
    with db() as c:
        return analytics(c,environment(),days=period())

@app.get(API+"/analytics/accounts/<aid>")
@app.get(API+"/analytics/creatives/<aid>")
def component_analytics(aid):
    env=environment()
    entity,key=("accounts","account_id") if request.path.startswith(API+"/analytics/accounts/") else ("assets","asset_id")
    with db() as c:
        item=pick(c,entity,aid)
        if entity=="accounts" and item["environment"]!=env:
            raise Rejected("Account not found in this environment.",404)
        counts=rows(c,f"""SELECT metrics.name,SUM(value) value FROM metrics JOIN jobs ON jobs.id=job_id
                    JOIN assignments ON assignments.id=assignment_id JOIN campaigns ON campaigns.id=jobs.campaign_id
                    WHERE assignments.{key}=? AND campaigns.environment=? GROUP BY metrics.name""",(aid,env))
        delivered=one(c,f"""SELECT COUNT(*) count FROM assignments JOIN jobs ON assignment_id=assignments.id
                    JOIN campaigns ON campaigns.id=assignments.campaign_id
                    WHERE assignments.{key}=? AND campaigns.environment=? AND jobs.state='Verified'""",(aid,env))
        return {"environment":env,"verified":delivered["count"],"metrics":{m["name"]:m["value"] for m in counts}}

@app.get(API+"/analytics/campaigns/<cid>")
def campaign_analytics(cid):
    with db() as c:
        cp=campaign(c,cid)
        return analytics(c,cp["environment"],cid,period())

def csv_response(header,records,filename):
    buffer=io.StringIO()
    writer=csv.writer(buffer)
    writer.writerow(header)
    writer.writerows(tuple("'"+v if isinstance(v,str) and v[:1] in "=+-@\t\r\n" else v for v in row) for row in records)
    return app.response_class(buffer.getvalue(),mimetype="text/csv",headers={"Content-Disposition":f'attachment; filename="{filename}"'})

@app.get(API+"/execution/export")
def export_events():
    with db() as c:
        records=recent(c,environment(),request.args.get("campaign"),500)
        header=("created","campaign_id","job_id","severity","kind","message")
        return csv_response(header,([r[k] for k in header] for r in records),"relay-execution.csv")

@app.get(API+"/analytics/campaigns/<cid>/export")
def report(cid):
    with db() as c:
        cp=campaign(c,cid)
        info=analytics(c,cp["environment"],cid,90)
        records=get_job_list(c,cid,cp["environment"])
        if request.args.get("format")=="csv":
            fields=("campaign_id","environment","account","asset","state","fee","currency","due","external_id","attempt","error")
            return csv_response(fields,([j[k] for k in fields] for j in records),cid+".csv")
        run=last_run(c,cid)
        return render_template_string("""<!doctype html><html lang=en><title>{{ cp.name }} · RELAY</title><meta charset=utf-8>
        <style>body{font:15px system-ui;margin:5vw;max-width:1000px;color:#192027} h1{font-size:42px;margin-bottom:0} table{width:100%;text-align:left;border-collapse:collapse}td,th{padding:8px;border-bottom:1px solid #ddd}small{color:#53606b} @media print{button{display:none}}</style>
        <p>RELAY / CAMPAIGN REPORT · {{ cp.environment|upper }} DATA</p><h1>{{ cp.name }}</h1><p>{{ cp.brand }} · {{cp.id}} · {{cp.state}}</p><button onclick="print()">Print / Save PDF</button>
        <h2>Executive summary</h2><p>{{cp.objective}} · {{info.published}} verified publications.</p><p>{{cp.brief}}</p>
        <h2>Budget utilisation</h2><p>Budget {{cp.currency}} {{'%.2f'|format(cp.budget/100)}} · {% for s in info.spend %}Recorded creator spend {{s.currency}} {{'%.2f'|format(s.value/100)}}{% else %}No spend recorded{% endfor %}</p>
        <h2>Recorded performance · last 90 days</h2>{% for k,v in info.metrics.items() %}<p>{{k|title}} {{v}}</p>{% else %}<p>Metrics unavailable.</p>{% endfor %}
        <p><small>Commercial outcomes require separate attribution evidence. Creator audience attributes do not guarantee organic geographic coverage.</small></p>
        {% if run %}<h2>Execution strategy</h2><p>{{run.output.count}} creators assigned. {{run.output.advice}}</p>{% endif %}
        <h2>Publication results</h2><table><thead><tr><th>Creator</th><th>Creative</th><th>Publication</th><th>Execution issues</th></tr></thead><tbody>
        {% for j in records %}<tr><td>{{j.account}}</td><td>{{j.asset}}</td><td>{{j.state}}</td><td>{{j.error or '—'}}</td></tr>{% endfor %}</tbody></table>
        <h2>Follow-up</h2><p>{% if info.jobs.get('Failed') or info.jobs.get('Blocked') or info.jobs.get('Unknown outcome') %}Review job exceptions before scheduling follow-up activity.{% else %}Compare recorded performance against the campaign objective before allocating the next creator budget.{% endif %}</p></html>""",cp=cp,info=info,records=records,run=run)

@app.get(API+"/simulation/status")
def simulation_status():
    with db() as c:
        return {"count":one(c,"SELECT COUNT(*) n FROM accounts WHERE environment='simulation'")["n"],
                "failures":int(setting(c,"failure_count","0")),"paused":setting(c,"worker_paused")=="1","emergency":setting(c,"emergency")=="1"}

@app.post(API+"/simulation/failures")
def failures():
    data=body()
    count=integer(data,"count",1,10)
    scenario=short(data,"scenario",30,"transient")
    if scenario not in ("transient","expired","format","timeout"):
        raise Rejected("Choose a supported simulation scenario.",400)
    with db(True) as c:
        set_setting(c,"failure_count",count)
        set_setting(c,"failure_kind",scenario)
        emit(c,"simulation",f"Simulated {scenario} faults armed · {count}",severity="warning")
    return {"count":count,"scenario":scenario}

@app.post(API+"/simulation/seed")
def initialize():
    seed()
    return simulation_status()

@app.post(API+"/simulation/restore-authorisations")
def restore_authorisations():
    with db(True) as c:
        count=c.execute("UPDATE accounts SET status='Ready' WHERE environment='simulation' AND status IN ('Review','Expired','Disconnected')").rowcount
        emit(c,"simulation",f"Fictional authorisations restored · {count}")
    return {"restored":count}

@app.post(API+"/simulation/reset")
def reset_simulation():
    if body().get("confirm")!="RESET SIMULATION":
        raise Rejected("Type RESET SIMULATION to confirm.")
    simulations="SELECT id FROM campaigns WHERE environment='simulation'"
    jobs=f"SELECT id FROM jobs WHERE campaign_id IN ({simulations})"
    runs=f"SELECT id FROM runs WHERE campaign_id IN ({simulations})"
    accounts="SELECT id FROM accounts WHERE environment='simulation'"
    with db(True) as c:
        c.execute(f"DELETE FROM events WHERE campaign_id IN ({simulations}) OR kind IN ('seed','simulation')")
        c.execute(f"DELETE FROM engagement_items WHERE account_id IN ({accounts})")
        c.execute(f"DELETE FROM engagement_posts WHERE account_id IN ({accounts})")
        c.execute(f"UPDATE studio_drafts SET campaign_id=NULL WHERE campaign_id IN ({simulations})")
        c.execute(f"UPDATE voice_profiles SET account_id=NULL WHERE account_id IN ({accounts})")
        for table,key,selection in [
            ("metrics","job_id",jobs),("attempts","job_id",jobs),("steps","run_id",runs),
            ("jobs","campaign_id",simulations),("assignments","campaign_id",simulations),("approvals","campaign_id",simulations),
            ("runs","campaign_id",simulations),("selections","campaign_id",simulations),("campaign_assets","campaign_id",simulations),
            ("group_members","account_id",accounts),("connections","account_id",accounts)]:
            c.execute(f"DELETE FROM {table} WHERE {key} IN ({selection})")
        c.execute(f"DELETE FROM campaigns WHERE id IN ({simulations})")
        c.execute(f"DELETE FROM accounts WHERE id IN ({accounts})")
        seed_records(c)
    return simulation_status()

@app.post(API+"/simulation/advance")
def advance():
    with db(True) as c:
        count=c.execute("""UPDATE jobs SET due=?,state='Queued',updated=? WHERE state IN ('Scheduled','Retry scheduled') AND campaign_id IN
                        (SELECT id FROM campaigns WHERE environment='simulation' AND state IN ('Scheduled','Running'))""",(stamp(),stamp())).rowcount
        emit(c,"simulation",f"Simulation advanced · {count} jobs now due")
        return {"advanced":count}

@app.post(API+"/settings/<key>")
def change_setting(key):
    if key not in ("emergency","worker_paused"):
        raise Rejected("Setting unavailable.",404)
    enabled=body().get("enabled")
    if not isinstance(enabled,bool):
        raise Rejected("Provide an enabled boolean.",400)
    with db(True) as c:
        set_setting(c,key,int(enabled))
        emit(c,"system",f"{key.replace('_',' ').capitalize()} {'enabled' if enabled else 'disabled'}",severity="warning")
    return {"enabled":enabled}

@app.get(API+"/integrations")
@app.get(API+"/integrations/instagram/status")
def integrations():
    with db() as c:
        connections=rows(c,"""SELECT accounts.id,accounts.handle,accounts.name,accounts.status,connections.refreshed,connections.refresh_error,connections.login_method,
                        (SELECT handle FROM voice_profiles WHERE voice_profiles.account_id=accounts.id) voice_profile
                        FROM accounts JOIN connections ON account_id=accounts.id WHERE accounts.environment='live'""")
        return {"instagram":{"browserless":browser_runtime.remote(),"embedded":os.getenv("RELAY_EMBEDDED_DISPLAY")=="1","oauth":graph.enabled(),"configured":graph.configured() if graph.enabled() else meta.configured(),"live_enabled":os.getenv("META_LIVE_ENABLED")=="1",
                            "connections":connections},
                "model":studio_claude.MODEL if studio_claude.available() else None}

@app.get(API+"/integrations/instagram/authorize")
def authorize():
    if not graph.configured():
        raise Rejected("Configure the Meta app, redirect and credential encryption key before connecting.")
    if graph.login_method()=="unified":
        origin=urlparse(os.environ["META_REDIRECT_URI"])
        if request.host.casefold()!=origin.netloc.casefold():
            return redirect(f"https://{origin.netloc}/#/integrations")
    state=secrets.token_urlsafe(32)
    sid=session.setdefault("oauth_sid",secrets.token_urlsafe(32))
    with db(True) as c:
        c.execute("DELETE FROM oauth_states WHERE expires<?",(stamp(),))
        c.execute("INSERT INTO oauth_states VALUES (?,?,?)",(state,sid,stamp(600)))
    return redirect(graph.authorize_url(state))

@app.get(API+"/integrations/instagram/callback")
def callback():
    if not graph.configured():
        abort(404)
    if not request.query_string:
        return "RELAY Instagram OAuth callback is reachable. Start authorisation from RELAY."
    state=request.args.get("state","")
    with db(True) as c:
        saved=one(c,"SELECT * FROM oauth_states WHERE state=?",(state,))
        if not saved or saved["expires"]<stamp() or saved["session_id"]!=session.get("oauth_sid"):
            raise Rejected("Invalid or expired Instagram authorisation state.",400)
        c.execute("DELETE FROM oauth_states WHERE state=?",(state,))
    code=request.args.get("code")
    if not code:
        raise Rejected("Instagram account authorisation was declined.",400)
    method=graph.login_method()
    records=graph.exchange_unified(code)
    with db(True) as c:
        for profile,external,scopes,token,expiry in records:
            handle=profile["username"]
            existing=one(c,"SELECT id FROM accounts WHERE environment='live' AND external_id=?",(external,))
            if not existing:
                existing=one(c,"SELECT id FROM accounts WHERE environment='live' AND handle=? COLLATE NOCASE",(handle,))
            aid=existing["id"] if existing else uid("ig")
            status="Ready" if graph.UNIFIED_SCOPE in scopes else "Review"
            c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,kind,external_id)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                         handle=excluded.handle,name=excluded.name,status=excluded.status,external_id=excluded.external_id,
                         followers=COALESCE(?,accounts.followers)""",
                      (aid,"live",handle,handle,"Unspecified","Professional","Unspecified",profile.get("followers_count",0),0,0,status,"Professional",external,profile.get("followers_count")))
            c.execute("""INSERT INTO connections(account_id,token,scopes,expires,login_method,business_id,config_id) VALUES (?,?,?,?,?,?,?)
                         ON CONFLICT(account_id) DO UPDATE SET token=excluded.token,scopes=excluded.scopes,expires=excluded.expires,
                         login_method=excluded.login_method,business_id=excluded.business_id,config_id=excluded.config_id,session=NULL,refresh_error=NULL,refresh_after=NULL""",
                      (aid,token,dump(scopes),expiry,method,profile.get("business_id"),profile.get("config_id")))
        emit(c,"integration",f"Authorised Instagram accounts connected · {len(records)}")
    return redirect("/#/integrations")

@app.route(API+"/integrations/instagram/password",methods=["POST"])
def connect_password():
    if graph.enabled():abort(404)
    data=body()
    username=data.get("username"); password=data.get("password")
    if not isinstance(username,str) or not isinstance(password,str):
        raise Rejected("Provide the account username and password.",400)
    verification=data.get("verification_code") if isinstance(data.get("verification_code"),str) else ""
    aid=tokens.connect_password(username,password,verification)
    with db() as c:
        account=one(c,"SELECT id,handle,status FROM accounts WHERE id=?",(aid,))
    return {"account":account},201

@app.post(API+"/integrations/instagram/browser")
def browser_signin_start():
    if graph.enabled() or browser_runtime.remote():abort(404)
    body()
    if not meta.configured():
        raise Rejected("Set META_TOKEN_KEY (a Fernet key) in the server environment first.")
    from .igbrowser import signin
    return {"token":signin.start()},202

@app.get(API+"/integrations/instagram/browser/<token>")
def browser_signin_status(token):
    from .igbrowser import signin
    status=signin.read_status(token)
    if not status:
        abort(404)
    return {key:status.get(key) for key in ("state","handle","account_id","error","signed_in")}

@app.post(API+"/integrations/instagram/test")
def check_connection():
    data=body()
    aid=short(data,"account_id",100,required=True)
    with db() as c:
        account=pick(c,"accounts",aid)
        conn=one(c,"SELECT * FROM connections WHERE account_id=?",(aid,))
    if not conn or not conn["token"]:
        raise Rejected("Connect the account first.")
    profile=meta.account_profile(account,conn)
    return {"ok":True,"username":profile.get("username")}

from .studio import claude as studio_claude, routes as studio_routes, tokens  # noqa: E402
studio_routes.register(app,API,body,short,campaign_input)
browserless.register(app,API,body)
if os.getenv('RELAY_EMBEDDED_DISPLAY')=='1':
    from . import viewer
    viewer.register(app,API)

@app.get("/")
@app.get("/<path:path>")
def frontend(path=""):
    if path and (DIST/path).is_file():
        return send_from_directory(DIST,path)
    if path.startswith("api/"):
        abort(404)
    if not (DIST/"index.html").exists():
        return "Build the web console with npm run build in web/.",503
    return send_from_directory(DIST,"index.html")

def create_app():
    if os.getenv("RELAY_REQUIRE_AUTH")=="1" or os.getenv("META_TOKEN_KEY") or os.getenv("META_LIVE_ENABLED")=="1":
        if not os.getenv("RELAY_ACCESS_PASSWORD") or len(os.getenv("RELAY_SESSION_KEY",""))<32 or os.getenv("RELAY_SECURE_COOKIE")!="1":
            raise RuntimeError("Instagram setup requires RELAY_ACCESS_PASSWORD, a stable RELAY_SESSION_KEY (32+ characters), and RELAY_SECURE_COOKIE=1.")
    seed()
    return app

if __name__=="__main__":
    from waitress import serve
    serve(create_app(),host=os.getenv("RELAY_HOST","127.0.0.1"),port=int(os.getenv("RELAY_PORT","8765")))
