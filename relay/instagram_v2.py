"""Permission-aware Instagram collection and explicitly reviewed public replies."""
import os
import re
from urllib.parse import quote
from statistics import median

from cryptography.fernet import InvalidToken

from . import meta
from .db import db, load, one, rows, setting, stamp, uid
from .workflow import Rejected

INSIGHT_METRICS=("reach","views","likes","comments","shares","saved","follows","profile_activity")
REEL_METRICS=("ig_reels_avg_watch_time","ig_reels_video_view_total_time")
SYNC_INTERVAL=3600
OPAQUE_ID=re.compile(r"[A-Za-z0-9_+=/-]{1,512}")


def account_connection(c,aid):
    return one(c,"""SELECT accounts.id,accounts.handle,accounts.external_id,accounts.status,connections.*
             FROM accounts JOIN connections ON account_id=accounts.id WHERE accounts.id=? AND environment='live'""",(aid,))


def capabilities(account):
    if not account or account["expires"]<=stamp() or account["status"]!="Ready":
        return dict.fromkeys(("insights","comments","messages"),"A current authorised Instagram connection is required.")
    unified=account["login_method"]=="unified"
    prefix="instagram_" if unified else "instagram_business_"
    scopes=load(account["scopes"])
    missing=lambda name: None if prefix+name in scopes else "Missing permission: "+prefix+name
    return {"insights":missing("manage_insights"),"comments":missing("manage_comments"),
            "messages":missing("manage_messages") or ("Unified Login messaging requires a verified Page messaging credential." if unified else None)}


def queue(c,aid):
    account=account_connection(c,aid)
    if not account:
        raise Rejected("An authorised Instagram account is required.",404)
    if all(capabilities(account).values()):
        raise Rejected("This connection has no Insights, comments or messaging permission for background collection.")
    previous=one(c,"SELECT * FROM intel_sync WHERE account_id=? AND mode='collect'",(aid,))
    if previous and previous["state"] in ("queued","working"):
        return previous
    if previous and previous["due"]>stamp():
        raise Rejected("This account was collected recently. The next refresh is available at "+previous["due"]+".",429)
    c.execute("""INSERT INTO intel_sync VALUES (?,'collect','queued',?,NULL,NULL,NULL,?)
                 ON CONFLICT(account_id,mode) DO UPDATE SET state='queued',due=excluded.due,error=NULL,updated=excluded.updated""",
              (aid,stamp(),stamp()))
    return one(c,"SELECT * FROM intel_sync WHERE account_id=? AND mode='collect'",(aid,))


def sample(call,scope,obj,fmt,metrics,params=None):
    snapshot=[]
    for metric in metrics:
        try:
            response=call(obj+"/insights",{"metric":metric,**(params or {})})
            item=next((i for i in response.get("data",[]) if i.get("name")==metric),{})
            value=item.get("total_value",{}).get("value")
            if value is None:
                values=item.get("values") or []
                value=values[-1].get("value") if values else None
            number=type(value) in (int,float)
            snapshot.append((scope,obj,fmt,metric,value if number else None,"reported" if number else "unavailable",
                             None if number else "Meta returned no numeric value."))
        except meta.ProviderError as exc:
            if exc.transient or exc.diagnostics.get("code") in (4,17,32,190,613):
                raise
            snapshot.append((scope,obj,fmt,metric,None,"unavailable",str(exc)))
    return snapshot


def audience_breakdown(call,external,metric,dimension,params):
    try:
        result=call(external+"/insights",{"metric":metric,"metric_type":"total_value","breakdown":dimension,**params})
        values={}
        for item in result.get("data",[]):
            for group in (item.get("total_value") or {}).get("breakdowns",[]):
                if group.get("dimension_keys")!=[dimension]:
                    continue
                for row in group.get("results",[]):
                    labels=row.get("dimension_values")
                    value=row.get("value")
                    if isinstance(labels,list) and len(labels)==1 and type(value) is int and value>=0:
                        label=str(labels[0])[:60]
                        values[label]=value
        if values:
            return [("account",external,None,metric+"."+label,value,"reported",dimension) for label,value in sorted(values.items())]
        reason="Meta did not return this breakdown."
    except meta.ProviderError as exc:
        if exc.transient or exc.diagnostics.get("code") in (4,17,32,190,613):
            raise
        reason=str(exc)
    return [("account",external,None,metric+"."+dimension,None,"unavailable",reason)]


def collect(account):
    limits=capabilities(account)
    access=meta.credential(account)
    login=account["login_method"]
    external=account["external_id"]
    def call(path,params=None):
        return meta.graph("GET",path,access,params=params,login=login)
    observations=[]
    messages=[]
    if not limits["insights"]:
        observations += sample(call,"account",external,None,("reach",),{"period":"day","metric_type":"time_series"})
        observations += audience_breakdown(call,external,"reach","follow_type",{"period":"day"})
        observations += audience_breakdown(call,external,"follower_demographics","country",
                                           {"period":"lifetime","timeframe":"this_month"})
        observations += sample(call,"account",external,None,("views","profile_links_taps","accounts_engaged"),
                               {"period":"day","metric_type":"total_value"})
    if not limits["insights"] or not limits["comments"]:
        recent=call(external+"/media",{"fields":"id,media_type,media_product_type,like_count,comments_count","limit":"8"}).get("data",[])
        for media in recent[:8]:
            mid=str(media.get("id",""))
            if not mid.isdecimal():
                continue
            fmt=media.get("media_type") or "unknown"
            if media.get("media_product_type")=="REELS":
                fmt="REELS"
            if not limits["insights"]:
                watch=REEL_METRICS if fmt=="REELS" else ()
                values=sample(call,"media",mid,fmt,INSIGHT_METRICS+watch)
                for metric,field in (("likes","like_count"),("comments","comments_count")):
                    if type(media.get(field)) is int:
                        values=[v for v in values if v[3]!=metric or v[5]=="reported"]
                        if not any(v[3]==metric for v in values):
                            values.append(("media",mid,fmt,metric,media[field],"reported",field))
                observations+=values
            if not limits["comments"]:
                comments=call(mid+"/comments",{"fields":"id,text,username,timestamp,from","limit":"20"}).get("data",[])
                for comment in comments[:20]:
                    sender=str((comment.get("from") or {}).get("id",""))
                    username=comment.get("username") or (comment.get("from") or {}).get("username") or ""
                    if sender==external or username.casefold()==account["handle"].casefold():
                        continue
                    messages.append(("comment",str(comment.get("id","")),username,username or "Instagram comment",
                                     str(comment.get("text",""))[:5000],comment.get("timestamp")))
    if not limits["messages"]:
        conversations=call(external+"/conversations",{"platform":"instagram","fields":"id","limit":"8"}).get("data",[])
        for thread in conversations[:8]:
            tid=str(thread.get("id",""))
            if not OPAQUE_ID.fullmatch(tid):
                continue
            items=(call(quote(tid,safe=""),{"fields":"messages.limit(8)"}).get("messages") or {}).get("data",[])
            for message in items[:8]:
                message_id=str(message.get("id",""))
                if not OPAQUE_ID.fullmatch(message_id):
                    continue
                try:
                    item=call(quote(message_id,safe=""),{"fields":"id,created_time,from,to,message"})
                except meta.ProviderError as exc:
                    if exc.transient or exc.diagnostics.get("code") in (4,17,32,190,613):
                        raise
                    continue
                sender=item.get("from") or {}
                if not sender.get("id") or str(sender["id"])==external or not item.get("message"):
                    continue
                user=sender.get("username") or "Instagram message"
                messages.append(("dm",tid,message_id,user,str(item["message"])[:5000],item.get("created_time")))
    return observations,messages


def persist(c,account,observations,messages):
    from .intelligence import thread_message
    aid=account["id"]
    for scope,obj,fmt,metric,value,state,reason in observations:
        job=one(c,"""SELECT jobs.id FROM jobs JOIN assignments ON assignment_id=assignments.id
                  WHERE external_id=? AND account_id=? AND state='Verified'""",(obj,aid)) if scope=="media" else None
        c.execute("""INSERT INTO intel_observations(account_id,job_id,scope,object_key,format,metric,value,state,reason,observed)
                     VALUES (?,?,?,?,?,?,?,?,?,?)""",(aid,job["id"] if job else None,scope,obj,fmt,metric,value,state,reason,stamp()))
    controlled={item["handle"].casefold() for item in rows(c,"SELECT handle FROM accounts WHERE environment='live'")}
    for channel,reference,participant,title,body,created in messages:
        if title.casefold() in controlled:
            continue
        if not body or (channel=="comment" and not reference.isdecimal()) or (channel=="dm" and not OPAQUE_ID.fullmatch(reference)):
            continue
        c.execute("""INSERT OR IGNORE INTO intel_threads VALUES (?,'live',NULL,NULL,?,?,?,?,?,?)""",
                  (uid("thread"),aid,channel,reference,participant,title[:150],stamp()))
        thread=one(c,"SELECT id FROM intel_threads WHERE account_id=? AND channel=? AND reference=?",(aid,channel,reference))
        thread_message(c,thread["id"],None,channel,body,"incoming","received",participant if channel=="dm" else reference,created)


def tick():
    with db(True) as c:
        c.execute("""UPDATE intel_sync SET state='failed',error='Collection interrupted. Try again after the cooldown.',
                     lease=NULL,claim=NULL WHERE state='working' AND lease<=?""",(stamp(),))
        if setting(c,"intel_paused")=="1":
            return
        if os.getenv("RELAY_INTEL_LIVE_SYNC")=="1":
            for item in rows(c,"""SELECT accounts.id FROM accounts JOIN connections ON account_id=accounts.id
                                LEFT JOIN intel_sync ON intel_sync.account_id=accounts.id AND mode='collect'
                                WHERE accounts.environment='live' AND (intel_sync.state IS NULL OR
                                (intel_sync.state NOT IN ('queued','working') AND due<=?)) LIMIT 25""",(stamp(),)):
                try:
                    queue(c,item["id"])
                except Rejected:
                    continue
        task=one(c,"SELECT * FROM intel_sync WHERE state='queued' AND due<=? ORDER BY updated LIMIT 1",(stamp(),))
        if not task:
            return
        claim=uid("sync")
        c.execute("UPDATE intel_sync SET state='working',lease=?,due=?,claim=?,updated=? WHERE account_id=? AND mode='collect'",
                  (stamp(1800),stamp(SYNC_INTERVAL),claim,stamp(),task["account_id"]))
        account=account_connection(c,task["account_id"])
    error=None
    observations,messages=[],[]
    try:
        if all(capabilities(account).values()):
            raise meta.ProviderError("No authorised collection capability is currently available.")
        observations,messages=collect(account)
    except meta.ProviderError as exc:
        error=str(exc)
    except (InvalidToken,KeyError,ValueError,TypeError):
        error="The stored Instagram credential or provider response could not be verified."
    with db(True) as c:
        if not one(c,"SELECT account_id FROM intel_sync WHERE claim=?",(claim,)):
            return
        if not error:
            persist(c,account,observations,messages)
        c.execute("UPDATE intel_sync SET state=?,lease=NULL,claim=NULL,error=?,updated=? WHERE claim=?",
                  ("failed" if error else "complete",error,stamp(),claim))


def performance(c,aid):
    conditions=" AND account_id=?" if aid else ""
    args=(aid,) if aid else ()
    observations=rows(c,"""SELECT * FROM intel_observations WHERE id IN (
                            SELECT MAX(id) FROM intel_observations WHERE 1=1"""+conditions+
                      " GROUP BY account_id,scope,object_key,metric) ORDER BY observed DESC,id DESC LIMIT 500",args)
    result={}
    for item in observations:
        key=(item["account_id"],item["object_key"])
        record=result.setdefault(key,{"account_id":key[0],"object_id":key[1],"scope":item["scope"],"format":item["format"],
                                      "metrics":{},"ratios":{},"job_id":item["job_id"]})
        record["metrics"][item["metric"]]={key:item[key] for key in ("value","state","reason","observed")}
    for record in result.values():
        metrics=record["metrics"]
        if record["scope"]!="media":
            buckets=[m for key,m in metrics.items() if key in ("reach.FOLLOWER","reach.NON_FOLLOWER","reach.UNKNOWN")]
            non_follower=metrics.get("reach.NON_FOLLOWER",{}).get("value")
            follower=metrics.get("reach.FOLLOWER",{}).get("value")
            if non_follower is not None and follower is not None and all(row["state"]=="reported" for row in buckets):
                total=sum(row["value"] for row in buckets)
                if total:
                    record["ratios"]["non_follower_reach_percent"]=100*non_follower/total
            continue
        reach=metrics.get("reach",{}).get("value")
        if reach and reach>0:
            for name in ("likes","comments","shares","saved","follows"):
                value=metrics.get(name,{}).get("value")
                if value is not None:
                    record["ratios"][name+"_per_reach"]=value/reach
            baseline=rows(c,"""SELECT value FROM intel_observations WHERE id IN (
                    SELECT MAX(id) FROM intel_observations WHERE account_id=? AND format=? AND object_key<>?
                    AND observed<? AND metric='reach' AND state='reported' GROUP BY object_key)""",
                  (record["account_id"],record["format"],record["object_id"],metrics["reach"]["observed"]))
            peers=[entry["value"] for entry in baseline if entry["value"]>0]
            if peers:
                record["ratios"]["historical_reach_multiplier"]=reach/median(peers)
                record["baseline_sample"]=len(peers)
    return list(result.values())


def reviewed_comment(thread_id,message_id):
    from . import pacing
    with db(True) as c:
        thread=one(c,"SELECT * FROM intel_threads WHERE id=? AND environment='live'",(thread_id,))
        draft=one(c,"SELECT * FROM intel_messages WHERE id=? AND thread_id=? AND state='review' AND direction='outgoing'",(message_id,thread_id))
        if not thread or not draft:
            raise Rejected("Choose a reply still awaiting review.",409)
        if thread["channel"]!="comment":
            raise Rejected("Sending direct messages is unavailable.",403)
        account=account_connection(c,thread["account_id"])
        issue=capabilities(account)["comments"]
        if issue or os.getenv("RELAY_INTEL_LIVE_REPLIES")!="1" or setting(c,"emergency")=="1":
            raise Rejected(issue or "Live replies must be enabled explicitly and the emergency stop cleared.",403)
        allowed=pacing.next_action(c,thread["account_id"],"reply")
        if allowed and allowed>stamp():
            raise Rejected("This account can send its next reply at "+allowed+".",429)
        pacing.reserve(c,thread["account_id"],"reply")
        c.execute("UPDATE intel_messages SET state='sending' WHERE id=?",(message_id,))
    try:
        response=meta.graph("POST",thread["reference"]+"/replies",meta.credential(account),
                            data={"message":draft["text"]},uncertain=True,login=account["login_method"])
        external=str(response.get("id",""))
        if not external.isdecimal():
            raise meta.ProviderError("Meta did not confirm the reply.",uncertain=True)
        state,error="sent",None
    except meta.ProviderError as exc:
        external,state,error=None,"reconcile" if exc.uncertain else "failed",str(exc)
    except (InvalidToken,KeyError,ValueError):
        external,state,error=None,"failed","The stored Instagram credential could not be verified."
    with db(True) as c:
        c.execute("UPDATE intel_messages SET state=?,external_id=? WHERE id=?",(state,external,message_id))
    return {"state":state,"error":error}
