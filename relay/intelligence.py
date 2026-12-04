"""Persistent account agents, simulation events and a bounded orchestration queue."""
import json
import logging
import time

from .db import MEDIA, db, dump, load, one, rows, setting, stamp, uid
from .intelligence_models import TOPICS, ModelFailure, analyse, call_model, configured, detect_topics, model_allowance, model_fallback, runtime_name
from .workflow import Rejected

PROFILES=(
    ("Horology editor","watches","Technical details, dimensions and movements"),
    ("Industrial designer","design","Visual hierarchy, ergonomics and legibility"),
    ("Photography editor","photography","Lighting, composition and evidence from images"),
    ("Engineering writer","technology","Mechanisms, materials and trade-offs"),
    ("Fashion editor","fashion","Styling and material choices"),
    ("Automotive writer","automotive","Vehicles, engineering and driving"),
    ("Travel editor","travel","Places, access and travel logistics"),
    ("Culture journalist","culture","Historical and cultural context"),
    ("Food editor","food","Ingredients, craft and provenance"),
    ("Business analyst","business","Positioning, economics and audience fit"),
)
WATCH_QUESTIONS={
    "movement":"Is the movement calibre documented, and how does it affect serviceability?",
    "dial":"Which design choices on the dial make it easier to read in changing light?",
    "mechanical":"Is the mechanical movement sourced or made in-house?",
    "chronograph":"What timing range can the chronograph measure?",
    "quartz":"Has the type of quartz movement or expected battery life been documented?",
    "bezel":"Is the bezel fixed or rotating, and what is its intended use?",
    "watch":"Which watch specifications would help a reader compare it with similar models?",
}
SIM_KINDS={"comment","reply","like","share","dm","repost"}

def identity(account):
    tags=detect_topics(account["category"])
    return {"editorial_identity":account["category"]+" editor","expertise":tags or [account["category"].casefold()],
            "categories":[account["category"]],"style":"Evidence-led, concise editorial discussion",
            "languages":[account["language"]],"audience":{"market":account["market"],"recorded_followers":account["followers"],
            "data_source":account["environment"]},"objectives":["Explain relevant subjects","Distinguish sources from inference"],
            "tools":(["simulation.post","simulation.discover","simulation.respond","simulation.remember"]
                     if account["environment"]=="simulation" else ["read.published_content","read.approved_knowledge","draft.for_review"])}

def ensure_agent(c,account):
    aid="agent-"+account["id"]
    c.execute("INSERT OR IGNORE INTO agents VALUES (?,?,?,'ready',?,?,?)",
              (aid,account["id"],dump(identity(account)),12000,stamp(),stamp()))
    return aid

def sync_agents(c):
    accounts=rows(c,"SELECT accounts.* FROM accounts LEFT JOIN agents ON account_id=accounts.id WHERE agents.id IS NULL")
    for account in accounts:
        ensure_agent(c,account)
    return len(accounts)

def hydrate(item,*fields):
    return {**item,**{field:load(item[field]) if item.get(field) else None for field in fields}}

def run_record(c,rid):
    item=one(c,"SELECT * FROM intel_runs WHERE id=?",(rid,))
    if not item:
        raise Rejected("Experiment not found.",404)
    return item

def add_edge(c,rid,source,target,kind):
    if source and target and source!=target:
        c.execute("""INSERT INTO intel_edges(run_id,source,target,kind,updated) VALUES (?,?,?,?,?)
                     ON CONFLICT(run_id,source,target,kind) DO UPDATE SET weight=weight+1,updated=excluded.updated""",
                  (rid,source,target,kind,stamp()))

def default_run(c):
    rid="lab-network"
    if not one(c,"SELECT id FROM intel_runs WHERE id=?",(rid,)):
        c.execute("INSERT INTO intel_runs(id,name,state,budget,token_budget,max_turns,created,updated) VALUES (?,?,'paused',5000,0,1,?,?)",
                  (rid,"Workspace simulation network",stamp(),stamp()))
    return rid

def create_run(c,name,count,budget,token_budget,max_turns,categories):
    rid=uid("lab")
    c.execute("INSERT INTO intel_runs(id,name,state,budget,token_budget,max_turns,created,updated) VALUES (?,?,'paused',?,?,?,?,?)",
              (rid,name,budget,token_budget,max_turns,stamp(),stamp()))
    for i in range(count):
        title,topic,style=PROFILES[i%len(PROFILES)]
        if categories:
            topic=categories[i%len(categories)]
            title=topic.title()+" editor"
        account_id=f"{rid}-{i+1:03}"
        handle=f"lab_{rid[4:]}_{i+1:03}"
        account={"id":account_id,"environment":"simulation","name":f"{title} {i+1:03}","category":topic,
                 "language":"English","market":"Lab","followers":0}
        c.execute("""INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,platform,kind)
                     VALUES (?,?,?,?,?,?,?,0,0,0,'Ready','Simulation','Lab account')""",
                  (account_id,"simulation",handle,account["name"],"Lab",topic,"English"))
        data=identity(account)
        data.update(editorial_identity=title,style=style if not categories else "Concise, evidence-led "+topic+" analysis")
        aid="agent-"+account_id
        c.execute("INSERT INTO agents VALUES (?,?,?,'ready',?,?,?)",(aid,account_id,dump(data),60000 if runtime_name()=="codex" else 12000,stamp(),stamp()))
        c.execute("INSERT INTO intel_members(run_id,agent_id) VALUES (?,?)",(rid,aid))
        add_edge(c,rid,account_id,aid,"operated by")
        for tag in data["expertise"]:
            add_edge(c,rid,aid,"topic:"+tag,"expertise")
    return run_record(c,rid)

def enqueue(c,rid,pid,aid,phase,thread="",turn=0):
    c.execute("""INSERT OR IGNORE INTO intel_tasks(id,run_id,post_id,agent_id,thread_id,phase,turn,state,created,updated)
                 VALUES (?,?,?,?,?,?,?,'queued',?,?)""",(uid("task"),rid,pid,aid,thread,phase,turn,stamp(),stamp()))

def add_post(c,rid,aid,title,caption,asset_id=None,cid=None,job_id=None):
    run=run_record(c,rid)
    if run["state"]=="budget":
        raise Rejected("Extend the experiment budget before introducing another post.")
    if not one(c,"SELECT 1 FROM intel_members WHERE run_id=? AND agent_id=?",(rid,aid)):
        raise Rejected("Choose an author from this experiment.",400)
    if asset_id and not one(c,"SELECT id FROM assets WHERE id=? AND status<>'Archived'",(asset_id,)):
        raise Rejected("The selected attachment is unavailable.",400)
    pid=uid("post")
    c.execute("INSERT INTO intel_posts(id,run_id,agent_id,campaign_id,asset_id,source_job,title,caption,created) VALUES (?,?,?,?,?,?,?,?,?)",
              (pid,rid,aid,cid,asset_id,job_id,title,caption,stamp()))
    add_edge(c,rid,aid,pid,"authored")
    if cid:
        add_edge(c,rid,cid,pid,"publication")
    if asset_id:
        add_edge(c,rid,pid,asset_id,"creative")
    enqueue(c,rid,pid,aid,"analyse")
    if run["state"]=="complete":
        c.execute("UPDATE intel_runs SET state='paused',updated=? WHERE id=?",(stamp(),rid))
    return one(c,"SELECT * FROM intel_posts WHERE id=?",(pid,))

def register_publication(c,job):
    if job["environment"]!="simulation" or one(c,"SELECT 1 FROM intel_posts WHERE source_job=?",(job["id"],)):
        return
    item=one(c,"""SELECT accounts.*,assets.id asset,assets.caption,campaigns.name campaign_title
        FROM jobs JOIN assignments ON assignment_id=assignments.id JOIN accounts ON account_id=accounts.id
        JOIN assets ON asset_id=assets.id JOIN campaigns ON jobs.campaign_id=campaigns.id WHERE jobs.id=?""",(job["id"],))
    if not item:
        return
    rid=default_run(c)
    sync_agents(c)
    c.execute("""INSERT OR IGNORE INTO intel_members(run_id,agent_id)
       SELECT ?,agents.id FROM agents JOIN accounts ON accounts.id=account_id
       WHERE accounts.environment='simulation' AND accounts.kind<>'Lab account' AND agents.state='ready' ORDER BY accounts.id LIMIT 250""",(rid,))
    if run_record(c,rid)["state"]=="budget":
        c.execute("UPDATE intel_runs SET state='paused',budget=budget+1000 WHERE id=?",(rid,))
    aid=ensure_agent(c,item)
    c.execute("INSERT OR IGNORE INTO intel_members(run_id,agent_id) VALUES (?,?)",(rid,aid))
    add_post(c,rid,aid,item["campaign_title"],item["caption"],item["asset"],job["campaign_id"],job["id"])

def remember(c,task,topic,kind,text):
    c.execute("INSERT INTO intel_memory VALUES (?,?,?,?,?,?,?,?)",
              (uid("memory"),task["agent_id"],task["run_id"],task["post_id"],kind,topic,text,stamp()))

def relevant_memory(c,task,topics):
    memories=rows(c,"""SELECT id,topic,kind,text,post_id FROM intel_memory WHERE agent_id=? AND run_id=? AND post_id<>?
                       ORDER BY created DESC,rowid DESC LIMIT 32""",(task["agent_id"],task["run_id"],task["post_id"]))
    return [m for m in memories if m["topic"] in topics][:5]

def thread_message(c,thread,author,kind,text,direction="internal",state="recorded",external_id=None,created=None):
    mid=uid("item")
    c.execute("INSERT OR IGNORE INTO intel_messages VALUES (?,?,?,?,?,?,?,?,?)",
              (mid,thread,author,external_id,kind,direction,text,state,created or stamp()))
    return mid

def add_interaction(c,rid,pid,aid,kind,text):
    if kind not in SIM_KINDS:
        raise Rejected("Choose a supported lab interaction.",400)
    post=one(c,"SELECT * FROM intel_posts WHERE id=? AND run_id=?",(pid,rid))
    if not post or not one(c,"SELECT 1 FROM intel_members WHERE run_id=? AND agent_id=?",(rid,aid)):
        raise Rejected("The post and account must belong to this experiment.",404)
    channel="dm" if kind=="dm" else "discussion"
    thread=one(c,"SELECT id FROM intel_threads WHERE run_id=? AND post_id=? AND channel=? AND participant=? ORDER BY rowid LIMIT 1",
               (rid,pid,channel,aid))
    if thread is None:
        tid=uid("thread")
        c.execute("INSERT INTO intel_threads VALUES (?,'simulation',?,?,NULL,?,NULL,?,?,?)",
                  (tid,rid,pid,channel,aid,post["title"],stamp()))
        add_edge(c,rid,pid,tid,"conversation")
    else:
        tid=thread["id"]
    thread_message(c,tid,aid,kind,text or kind)
    add_edge(c,rid,aid,post["agent_id"],kind)
    add_edge(c,rid,aid,tid,"participated in")
    return tid

def claim_one(c):
    expired=rows(c,"SELECT id,tries,agent_id FROM intel_tasks WHERE state='working' AND lease<=?",(stamp(),))
    for item in expired:
        c.execute("UPDATE intel_tasks SET state=?,output=?,lease=NULL,claim=NULL,updated=? WHERE id=?",
                  ("queued" if item["tries"]<2 else "failed",dump({"error":"Task lease expired"}),stamp(),item["id"]))
        c.execute("UPDATE agents SET state='ready' WHERE id=? AND state='working'",(item["agent_id"],))
    if setting(c,"intel_paused")=="1":
        return None
    c.execute("UPDATE intel_runs SET state='budget' WHERE state='running' AND used>=budget AND EXISTS (SELECT 1 FROM intel_tasks WHERE run_id=intel_runs.id AND state='queued')")
    c.execute("UPDATE intel_runs SET state='complete' WHERE state='running' AND NOT EXISTS (SELECT 1 FROM intel_tasks WHERE run_id=intel_runs.id AND state IN ('queued','working'))")
    if one(c,"SELECT id FROM intel_tasks WHERE state='working' LIMIT 1"):
        return None
    task=one(c,"""SELECT intel_tasks.*,intel_runs.max_turns,intel_runs.token_budget,intel_runs.token_budget-intel_runs.tokens AS tokens_left,
               agents.identity,agents.token_budget-intel_members.tokens AS agent_tokens
               FROM intel_tasks JOIN intel_runs ON intel_runs.id=intel_tasks.run_id JOIN agents ON agents.id=intel_tasks.agent_id
               JOIN intel_members ON intel_members.run_id=intel_tasks.run_id AND intel_members.agent_id=agents.id
               WHERE intel_tasks.state='queued' AND intel_runs.state='running' AND used<budget AND agents.state='ready'
               ORDER BY intel_tasks.created,intel_tasks.rowid LIMIT 1""")
    if not task:
        return None
    claim=uid("claim")
    c.execute("UPDATE intel_tasks SET state='working',tries=tries+1,lease=?,claim=?,updated=? WHERE id=?",(stamp(150),claim,stamp(),task["id"]))
    c.execute("UPDATE intel_runs SET used=used+1,clock=clock+1,updated=? WHERE id=?",(stamp(),task["run_id"]))
    c.execute("UPDATE agents SET state='working',updated=? WHERE id=?",(stamp(),task["agent_id"]))
    task["claim"]=claim
    return hydrate(task,"identity")

def context_for(c,task):
    post=hydrate(one(c,"SELECT * FROM intel_posts WHERE id=?",(task["post_id"],)),"analysis")
    asset=one(c,"SELECT * FROM assets WHERE id=?",(post["asset_id"],)) if post["asset_id"] else None
    topics=(post["analysis"] or {}).get("topics",[])
    memory=relevant_memory(c,task,topics)
    known=rows(c,"""SELECT id,topic,text,provenance,category FROM intel_knowledge WHERE environment='simulation'
                    AND (run_id=? OR run_id IS NULL) ORDER BY created DESC LIMIT 30""",(task["run_id"],))
    known=[item for item in known if item["topic"] in topics][:5]
    answers=rows(c,"SELECT kind,text,direction FROM intel_messages WHERE thread_id=? ORDER BY rowid DESC LIMIT 5",(task["thread_id"],))
    return post,asset,memory,known,answers

def evaluate(task,post,asset,memory,known,answers):
    budget=min(task["tokens_left"],task["agent_tokens"])
    if task["phase"]=="analyse":
        return analyse(post,asset,MEDIA/asset["file"] if asset else None,budget>=model_allowance(analysis=True))
    analysis=post["analysis"] or {}
    topics=analysis.get("topics",[])
    facts=analysis.get("claims",[])
    expertise=task["identity"]["expertise"]
    matched=[topic for topic in topics if topic in expertise]
    phase=task["phase"]
    outcome={"engine":"deterministic","tokens":0,"memory_refs":[m["id"] for m in memory],
             "knowledge_refs":[v["id"] for v in known],"topics":matched,"evidence":"Source-derived context"}
    topic=(matched or topics or ["editorial"])[0]
    model=configured()
    if model and budget>=model_allowance():
        if phase=="discover":
            purpose=("Decide whether this editorial agent can contribute meaningfully to this post. Choose comment or decline. "
                     "Return JSON with kind, text and reason. If commenting, ask a specific source-grounded question or offer a specific insight. "
                     "If declining, return empty text and state why. Never invent facts.")
            allowed=("comment","decline")
        else:
            purpose=("Decide how to respond to the latest message. Choose reply or decline. Return JSON with kind, text, and reason. "
                     "Use the source as evidence and identify unknowns. If declining return empty text. Never invent facts.")
            allowed=("reply","decline")
        context={"identity":task["identity"]["editorial_identity"],"expertise":expertise,"phase":phase,
                 "title":post["title"][:120],"caption":post["caption"][:500],"source_facts":[fact[:170] for fact in facts[:3]],
                 "visual_observations":analysis.get("visual_observations",[])[:4],
                 "memory":[m["text"][:100] for m in memory[:2]],"references":[k["text"][:130] for k in known[1:3]],
                 "latest_messages":[answer["text"][:220] for answer in answers[:2]]}
        try:
            result,usage=call_model(model,purpose,json.dumps(context,ensure_ascii=False))
            kind,text,reason=(result.get(field) for field in ("kind","text","reason"))
            if kind in allowed and isinstance(text,str) and (kind=="decline" or text.strip()) and isinstance(reason,str) and reason.strip():
                return {**outcome,**usage,"kind":kind,"text":text[:900].strip() if kind!="decline" else "",
                        "reason":reason[:450].strip(),"topic":topic,"evidence":"Provider decision using source context"}
            outcome.update(model_fallback("Model output did not match the decision fields.",usage))
        except ModelFailure as error:
            outcome.update(model_fallback(str(error),error.telemetry))
    elif model:
        outcome["warning"]="Model budget unavailable for this task."
    else:
        outcome["warning"]="No text model is configured."
    if phase=="discover" and not matched:
        return {**outcome,"kind":"decline","reason":"No overlap between the post topics and this account’s expertise.","text":""}
    outcome["topic"]=topic
    if phase=="discover":
        text=(post["title"]+" "+post["caption"]).casefold()
        if topic=="watches":
            choice=next((key for key in WATCH_QUESTIONS if key!="watch" and key in text),"watch")
            draft=WATCH_QUESTIONS[choice]
        else:
            draft=f"From a {topic} perspective, what evidence in «{post['title']}» should a reader use to compare it with similar work?"
        if memory:
            draft=f"Following our earlier {topic} discussion, {draft[0].lower()+draft[1:]}"
        kind="comment"
    elif phase=="answer":
        question=answers[0]["text"] if answers else ""
        terms=set(question.casefold().replace("?","").split())
        ranked=sorted(facts,key=lambda f:-len(terms.intersection(f.casefold().split())))
        evidence=ranked[0] if ranked else ""
        draft=f"The source says: «{evidence}»." if evidence else "The attached source does not substantiate that detail."
        draft+=" This source leaves other specifications open." if evidence else " I’d verify that specification before citing it."
        kind="reply"
    else:
        draft=(f"I’ll retain this source detail for future {topic} coverage: «{facts[0]}»"
               if facts else f"I’ll keep this {topic} question open until there’s a source we can cite.")
        kind="reply"
    return {**outcome,"kind":kind,"text":draft,"reason":"Matched account expertise" if matched else "Reply to a thread participant"}

def commit_task(c,task,post,result):
    c.execute("UPDATE intel_tasks SET state=?,output=?,lease=NULL,claim=NULL,updated=? WHERE id=?",
              ("failed" if result["engine"]=="failed" else "done",dump(result),stamp(),task["id"]))
    tokens=result.get("budget_tokens",result.get("tokens")) or 0
    c.execute("UPDATE intel_runs SET tokens=tokens+?,updated=? WHERE id=?",(tokens,stamp(),task["run_id"]))
    c.execute("UPDATE intel_members SET tokens=tokens+? WHERE run_id=? AND agent_id=?",(tokens,task["run_id"],task["agent_id"]))
    c.execute("UPDATE agents SET state='ready',updated=? WHERE id=? AND state='working'",(stamp(),task["agent_id"]))
    if result["engine"]=="failed":
        return
    rid,pid,aid=task["run_id"],post["id"],task["agent_id"]
    phase=task["phase"]
    if phase=="analyse":
        c.execute("UPDATE intel_posts SET analysis=? WHERE id=?",(dump(result),pid))
        for topic in result["topics"]:
            add_edge(c,rid,pid,"topic:"+topic,"about")
        for member in rows(c,"SELECT agent_id FROM intel_members WHERE run_id=? AND agent_id<>? ORDER BY agent_id",(rid,aid)):
            enqueue(c,rid,pid,member["agent_id"],"discover")
        c.execute("INSERT INTO intel_knowledge VALUES (?,?,?,?,?,?,?,?,?)",
                  (uid("note"),"simulation",rid,pid,"content analysis",result["theme"],
                   post["title"]+" · "+(" ".join(result["claims"]) or post["caption"][:500]),result["engine"],stamp()))
        remember(c,task,result["theme"],"publication",post["title"]+" · "+post["caption"][:400])
    elif result["kind"]!="decline":
        text=result["text"]
        tid=task["thread_id"]
        if phase=="discover":
            tid=add_interaction(c,rid,pid,aid,result["kind"],text)
            if task["max_turns"]>0:
                enqueue(c,rid,pid,post["agent_id"],"answer",tid,1)
        else:
            thread_message(c,tid,aid,"reply",text)
            peer=one(c,"SELECT participant FROM intel_threads WHERE id=?",(tid,))["participant"]
            add_edge(c,rid,aid,peer if phase=="answer" else post["agent_id"],"reply")
            add_edge(c,rid,aid,tid,"participated in")
            if task["turn"]<task["max_turns"]:
                if phase=="answer" and peer:
                    enqueue(c,rid,pid,peer,"follow-up",tid,task["turn"]+1)
                elif phase=="follow-up":
                    enqueue(c,rid,pid,post["agent_id"],"answer",tid,task["turn"]+1)
        remember(c,task,result.get("topic","editorial"),result["kind"],post["title"]+" · "+text)

def tick():
    with db(True) as c:
        task=claim_one(c)
        if not task:
            return False
    start=time.perf_counter()
    try:
        with db() as c:
            post,*rest=context_for(c,task)
        result=evaluate(task,post,*rest)
        if runtime_name()=="codex" and task["token_budget"]>0 and result["engine"]!="llm":
            # A Codex experiment must never emit a conversation from a rules fallback.
            result={key:result[key] for key in ("model_attempt","tokens","budget_tokens","usd") if key in result} | {
                "engine":"failed","error":result.get("warning") or "Codex did not produce a validated decision."}
        result["execution_duration_ms"]=round((time.perf_counter()-start)*1000,2)
        with db(True) as c:
            valid=one(c,"SELECT id FROM intel_tasks WHERE id=? AND state='working' AND claim=?",(task["id"],task["claim"]))
            if valid:
                commit_task(c,task,post,result)
    except Exception:
        logging.getLogger(__name__).exception("Agent task processing failed")
        with db(True) as c:
            changed=c.execute("UPDATE intel_tasks SET state='failed',output=?,lease=NULL,claim=NULL,updated=? WHERE id=? AND claim=?",
                              (dump({"engine":"failed","tokens":None,"execution_duration_ms":round((time.perf_counter()-start)*1000,2),
                                     "error":"Agent task failed while processing the record."}),stamp(),task["id"],task["claim"])).rowcount
            if changed:
                c.execute("UPDATE agents SET state='ready' WHERE id=? AND state='working'",(task["agent_id"],))
    return True


def reset_simulated_intelligence(c):
    c.execute("DELETE FROM intel_messages WHERE thread_id IN (SELECT id FROM intel_threads WHERE environment='simulation')")
    c.execute("DELETE FROM intel_threads WHERE environment='simulation'")
    for table in ("intel_tasks","intel_memory","intel_edges","intel_members"):
        c.execute(f"DELETE FROM {table} WHERE run_id IN (SELECT id FROM intel_runs)")
    c.execute("DELETE FROM intel_knowledge WHERE environment='simulation'")
    c.execute("DELETE FROM intel_posts")
    c.execute("DELETE FROM intel_runs")
    c.execute("DELETE FROM agents WHERE account_id IN (SELECT id FROM accounts WHERE environment='simulation')")
