"""Workspace API for persistent agents and isolated experiments."""
import re

from flask import Blueprint, request

from . import intelligence as intel
from .db import db, one, rows, set_setting, setting, stamp, uid
from .intelligence_models import configured,model_allowance,provider,runtime_name
from .workflow import Rejected

bp=Blueprint("intelligence",__name__,url_prefix="/api/v1/intelligence")
PRESETS={5,10,25,100,250}


@bp.get("/agents")
def agents():
    from .app import environment
    env=environment()
    run=request.args.get("run")
    with db(True) as c:
        intel.sync_agents(c)
        found=rows(c,"""SELECT agents.*,accounts.environment,accounts.handle,accounts.name FROM agents
                         JOIN accounts ON account_id=accounts.id WHERE accounts.environment=?
                         AND (? IS NULL OR EXISTS (SELECT 1 FROM intel_members WHERE agent_id=agents.id AND run_id=?))
                         ORDER BY accounts.handle LIMIT 1000""",(env,run,run))
    return {"items":[intel.hydrate(item,"identity") for item in found]}


@bp.route("/agents/<aid>",methods=["GET","PATCH"])
def agent(aid):
    from .app import body, environment, integer, short
    env=environment()
    with db(request.method=="PATCH") as c:
        item=one(c,"""SELECT agents.*,accounts.handle,accounts.name,accounts.environment FROM agents
                       JOIN accounts ON account_id=accounts.id WHERE agents.id=? AND accounts.environment=?""",(aid,env))
        if not item:
            raise Rejected("Agent not found in this environment.",404)
        if request.method=="PATCH":
            data=body()
            state=short(data,"state",10,default=item["state"])
            budget=integer(data,"token_budget",item["token_budget"],200000)
            if state not in ("ready","paused") or item["state"]=="working":
                raise Rejected("Wait for any running task, then choose ready or paused.")
            c.execute("UPDATE agents SET state=?,token_budget=?,updated=? WHERE id=?",(state,budget,stamp(),aid))
            item.update(state=state,token_budget=budget)
        item=intel.hydrate(item,"identity")
        item["memory"]=rows(c,"SELECT * FROM intel_memory WHERE agent_id=? ORDER BY rowid DESC LIMIT 40",(aid,))
        item["relationships"]=rows(c,"SELECT * FROM intel_edges WHERE source=? OR target=? ORDER BY weight DESC LIMIT 30",(aid,aid))
        item["activity"]=[intel.hydrate(t,"output") for t in rows(c,"SELECT * FROM intel_tasks WHERE agent_id=? ORDER BY rowid DESC LIMIT 20",(aid,))]
        item["knowledge"]=rows(c,"""SELECT DISTINCT intel_knowledge.id,intel_knowledge.topic,intel_knowledge.text,intel_knowledge.provenance
          FROM intel_knowledge WHERE environment=? AND (run_id IS NULL OR run_id IN (SELECT run_id FROM intel_members WHERE agent_id=?))
          ORDER BY intel_knowledge.rowid DESC LIMIT 20""",(env,aid))
        item["publications"]=rows(c,"""SELECT jobs.id,jobs.external_id,jobs.state, campaigns.name FROM jobs
                JOIN assignments ON assignment_id=assignments.id JOIN campaigns ON jobs.campaign_id=campaigns.id
                WHERE assignments.account_id=? AND jobs.state='Verified' ORDER BY jobs.updated DESC LIMIT 20""",(item["account_id"],))
    return item


def experiment_list(c):
    return rows(c,"""SELECT intel_runs.*,(SELECT COUNT(*) FROM intel_members WHERE run_id=intel_runs.id) AS agents,
                     (SELECT COUNT(*) FROM intel_posts WHERE run_id=intel_runs.id) AS posts,
                     (SELECT COUNT(*) FROM intel_threads WHERE run_id=intel_runs.id) AS threads
                     FROM intel_runs ORDER BY created DESC,rowid DESC LIMIT 50""")


@bp.route("/experiments",methods=["GET","POST"])
def experiments():
    from .app import body, integer, short
    if request.method=="GET":
        with db() as c:
            return {"items":experiment_list(c)}
    data=body()
    count=integer(data,"count",10,250)
    if count not in PRESETS:
        raise Rejected("Choose 5, 10, 25, 100 or 250 agents.",400)
    categories=[part.strip().casefold() for part in short(data,"categories",300).split(",") if part.strip()]
    with db(True) as c:
        result=intel.create_run(c,short(data,"name",100,required=True),count,
                               max(count,integer(data,"budget",count*5,100000)),
                               integer(data,"token_budget",200000 if runtime_name()=="codex" else 0,1000000),min(6,integer(data,"max_turns",2,6)),categories)
    return result,201


def experiment_detail(c,rid):
    run=intel.run_record(c,rid)
    run["members"]=rows(c,"""SELECT agents.id,accounts.handle,accounts.name,accounts.category,intel_members.tokens,agents.state
                              FROM intel_members JOIN agents ON agents.id=agent_id JOIN accounts ON accounts.id=account_id
                              WHERE run_id=? ORDER BY accounts.handle""",(rid,))
    run["posts"]=[intel.hydrate(p,"analysis") for p in rows(c,"SELECT * FROM intel_posts WHERE run_id=? ORDER BY rowid DESC LIMIT 100",(rid,))]
    run["queue"]={x["state"]:x["total"] for x in rows(c,"SELECT state,COUNT(*) total FROM intel_tasks WHERE run_id=? GROUP BY state",(rid,))}
    run["interactions"]={x["kind"]:x["total"] for x in rows(c,"""SELECT kind,COUNT(*) total FROM intel_messages JOIN intel_threads
                         ON thread_id=intel_threads.id WHERE run_id=? GROUP BY kind""",(rid,))}
    costs=rows(c,"SELECT json_extract(output,'$.usd') cost FROM intel_tasks WHERE run_id=? AND state='done' AND json_extract(output,'$.engine')='llm'",(rid,))
    from decimal import Decimal
    billed=[cost["cost"] for cost in costs]
    run["model_cost_usd"]=str(sum(Decimal(cost) for cost in billed)) if billed and all(cost is not None for cost in billed) else None
    run["memory"]=one(c,"SELECT COUNT(*) n FROM intel_memory WHERE run_id=?",(rid,))["n"]
    return run


@bp.get("/experiments/<rid>")
def experiment(rid):
    with db() as c:
        return experiment_detail(c,rid)


@bp.post("/experiments/<rid>/control")
def control(rid):
    from .app import body, integer
    data=body()
    action=data.get("action")
    with db(True) as c:
        run=intel.run_record(c,rid)
        if action in ("start","resume"):
            if run["used"]>=run["budget"]:
                raise Rejected("Add more actions to the experiment budget first.")
            c.execute("UPDATE intel_runs SET state='running',updated=? WHERE id=?",(stamp(),rid))
        elif action=="pause":
            c.execute("UPDATE intel_runs SET state='paused',updated=? WHERE id=?",(stamp(),rid))
        elif action=="extend":
            c.execute("""UPDATE intel_runs SET budget=MIN(100000,budget+?),token_budget=MIN(1000000,token_budget+?),
                         state=CASE WHEN state='budget' THEN 'paused' ELSE state END,updated=? WHERE id=?""",
                      (integer(data,"actions",100,10000),integer(data,"tokens",0,100000),stamp(),rid))
        elif action=="advance":
            c.execute("UPDATE intel_runs SET clock=clock+?,updated=? WHERE id=?",(integer(data,"steps",1,10000),stamp(),rid))
        else:
            raise Rejected("Choose start, resume, pause, extend, or advance.",400)
        return experiment_detail(c,rid)


@bp.post("/experiments/<rid>/posts")
def post(rid):
    from .app import body, short
    data=body()
    with db(True) as c:
        result=intel.add_post(c,rid,short(data,"agent_id",100,required=True),short(data,"title",120,required=True),
                              short(data,"caption",4000,required=True),short(data,"asset_id",100) or None)
    return result,201


@bp.post("/experiments/<rid>/interactions")
def interaction(rid):
    from .app import body, short
    data=body()
    with db(True) as c:
        tid=intel.add_interaction(c,rid,short(data,"post_id",100,required=True),short(data,"agent_id",100,required=True),
                                  short(data,"kind",16,required=True),short(data,"text",1000))
    return {"thread_id":tid},201


@bp.get("/experiments/<rid>/export")
def export(rid):
    with db() as c:
        result=experiment_detail(c,rid)
        result["activity"]=[intel.hydrate(t,"output") for t in rows(c,"SELECT * FROM intel_tasks WHERE run_id=? ORDER BY rowid",(rid,))]
        result["conversations"]=conversation_records(c,"simulation",rid,limit=None)
        result["knowledge"]=rows(c,"SELECT * FROM intel_knowledge WHERE run_id=?",(rid,))
        result["relationships"]=rows(c,"SELECT * FROM intel_edges WHERE run_id=?",(rid,))
        result["memories"]=rows(c,"SELECT * FROM intel_memory WHERE run_id=?",(rid,))
    return result,200,{"Content-Disposition":f'attachment; filename="{rid}.json"'}


@bp.get("/experiments/<rid>/graph")
def graph(rid):
    with db() as c:
        run=intel.run_record(c,rid)
        edges=rows(c,"SELECT source,target,kind,weight FROM intel_edges WHERE run_id=? ORDER BY weight DESC,id",(rid,))
        nodes={}
        entities=[
            ("agent", "SELECT agents.id,accounts.name label FROM intel_members JOIN agents ON agents.id=agent_id JOIN accounts ON accounts.id=account_id WHERE run_id=?"),
            ("account","SELECT accounts.id,accounts.handle label FROM intel_members JOIN agents ON agents.id=agent_id JOIN accounts ON accounts.id=account_id WHERE run_id=?"),
            ("publication","SELECT id,title label FROM intel_posts WHERE run_id=?"),
            ("conversation","SELECT id,title label FROM intel_threads WHERE run_id=?"),
            ("campaign","SELECT DISTINCT campaigns.id,campaigns.name label FROM intel_posts JOIN campaigns ON campaign_id=campaigns.id WHERE run_id=?"),
            ("creative","SELECT DISTINCT assets.id,assets.name label FROM intel_posts JOIN assets ON asset_id=assets.id WHERE run_id=?")
        ]
        for kind,query in entities:
            for node in rows(c,query,(rid,)):
                nodes[node["id"]]={**node,"kind":kind}
        for edge in edges:
            for key in ("source","target"):
                identifier=edge[key]
                if identifier.startswith("topic:"):
                    nodes[identifier]={"id":identifier,"label":identifier[6:],"kind":"topic"}
        return {"run":run["name"],"nodes":list(nodes.values()),
                "edges":[edge for edge in edges if edge["source"] in nodes and edge["target"] in nodes]}


@bp.get("/live-graph")
def live_graph():
    with db() as c:
        accounts=rows(c,"SELECT id,handle FROM accounts WHERE environment='live' ORDER BY handle LIMIT 250")
        agents=rows(c,"SELECT agents.id,account_id,accounts.name FROM agents JOIN accounts ON accounts.id=account_id WHERE environment='live' LIMIT 250")
        posts=rows(c,"""SELECT jobs.id, jobs.campaign_id, accounts.id account_id, assets.id asset_id, assets.name, campaigns.name campaign
                    FROM jobs JOIN assignments ON assignment_id=assignments.id JOIN accounts ON accounts.id=account_id
                    JOIN assets ON assets.id=asset_id JOIN campaigns ON campaigns.id=jobs.campaign_id
                    WHERE campaigns.environment='live' AND jobs.state='Verified' ORDER BY jobs.updated DESC LIMIT 100""")
        threads=rows(c,"SELECT id,title,account_id FROM intel_threads WHERE environment='live' ORDER BY rowid DESC LIMIT 80")
        observed=rows(c,"""SELECT job_id,COUNT(DISTINCT metric) total FROM intel_observations WHERE job_id IS NOT NULL
                        AND state='reported' GROUP BY job_id LIMIT 100""")
    nodes,edges={},[]
    def node(key,label,kind):
        nodes[key]={"id":key,"label":label,"kind":kind}
    def connect(source,target,kind,weight=1):
        edges.append({"source":source,"target":target,"kind":kind,"weight":weight})
    for account in accounts:
        node(account["id"],"@"+account["handle"],"account")
    for agent in agents:
        node(agent["id"],agent["name"],"agent")
        connect(agent["account_id"],agent["id"],"operated by")
    for post in posts:
        node(post["id"],post["name"],"publication")
        node(post["asset_id"],post["name"],"creative")
        node(post["campaign_id"],post["campaign"],"campaign")
        connect(post["account_id"],post["id"],"published")
        connect(post["campaign_id"],post["id"],"publication")
        connect(post["id"],post["asset_id"],"creative")
    for thread in threads:
        node(thread["id"],thread["title"],"conversation")
        connect(thread["account_id"],thread["id"],"inbox")
    for observation in observed:
        key="observations:"+observation["job_id"]
        if observation["job_id"] in nodes:
            node(key,str(observation["total"])+" reported metrics","performance")
            connect(observation["job_id"],key,"observed",observation["total"])
    return {"nodes":list(nodes.values()),"edges":[e for e in edges if e["source"] in nodes and e["target"] in nodes]}


@bp.get("/activity")
def activity():
    rid=request.args.get("run")
    with db() as c:
        query="""SELECT intel_tasks.*,accounts.handle,intel_posts.title FROM intel_tasks JOIN agents ON intel_tasks.agent_id=agents.id
                 JOIN accounts ON account_id=accounts.id JOIN intel_posts ON post_id=intel_posts.id
                 WHERE (? IS NULL OR intel_tasks.run_id=?) ORDER BY intel_tasks.updated DESC,intel_tasks.rowid DESC LIMIT 140"""
        return {"items":[intel.hydrate(item,"output") for item in rows(c,query,(rid,rid))]}


def conversation_records(c,env,rid,limit=80):
    sql="""SELECT intel_threads.*,accounts.handle FROM intel_threads LEFT JOIN accounts ON account_id=accounts.id
           WHERE intel_threads.environment=? AND (? IS NULL OR run_id=?) ORDER BY intel_threads.rowid DESC"""
    items=rows(c,sql+(" LIMIT ?" if limit else ""),(env,rid,rid,limit) if limit else (env,rid,rid))
    for item in items:
        item["messages"]=rows(c,"""SELECT intel_messages.*,accounts.handle FROM intel_messages LEFT JOIN agents ON agent_id=agents.id
                        LEFT JOIN accounts ON agents.account_id=accounts.id WHERE thread_id=? ORDER BY intel_messages.created,intel_messages.rowid""",(item["id"],))
    return items


@bp.get("/conversations")
def conversations():
    from .app import environment
    with db() as c:
        return {"items":conversation_records(c,environment(),request.args.get("run"))}


@bp.route("/knowledge",methods=["GET","POST"])
def knowledge():
    from .app import body, environment, short
    env=environment()
    if request.method=="GET":
        rid=request.args.get("run")
        with db() as c:
            return {"items":rows(c,"""SELECT * FROM intel_knowledge WHERE environment=? AND (? IS NULL OR run_id=? OR run_id IS NULL)
                                      ORDER BY rowid DESC LIMIT 100""",(env,rid,rid))}
    data=body()
    rid=short(data,"run_id",100) or None
    with db(True) as c:
        if rid:
            if env!="simulation":
                raise Rejected("A lab experiment can only contain simulation knowledge.",400)
            intel.run_record(c,rid)
        item=(uid("note"),env,rid,None,"editorial reference",short(data,"topic",80,required=True).casefold(),
              short(data,"text",3000,required=True),short(data,"provenance",200,required=True),stamp())
        c.execute("INSERT INTO intel_knowledge VALUES (?,?,?,?,?,?,?,?,?)",item)
    return {"id":item[0]},201


@bp.get("/recommendations")
def recommendations():
    from .app import environment
    from .intelligence_models import detect_topics
    from .instagram_v2 import performance
    env=environment()
    topic=request.args.get("topic","").strip().casefold()[:80]
    if not topic:
        raise Rejected("Enter a topic to find related source records.",400)
    tags=set(detect_topics(topic))|{topic}
    rid=request.args.get("run") if env=="simulation" else None
    with db() as c:
        sources=rows(c,"""SELECT id,category,topic,text,provenance FROM intel_knowledge WHERE environment=?
                         AND (? IS NULL OR run_id=? OR run_id IS NULL) ORDER BY rowid DESC LIMIT 150""",(env,rid,rid))
        matched=[record for record in sources if record["topic"].casefold() in tags][:8]
        evidence=[]
        if env=="live":
            observations={record["job_id"]:record for record in performance(c,None) if record["job_id"]}
            history=rows(c,"""SELECT jobs.id,campaigns.name title,campaigns.objective,assets.caption,assignments.format,accounts.handle
                            FROM jobs JOIN assignments ON assignment_id=assignments.id JOIN campaigns ON campaigns.id=jobs.campaign_id
                            JOIN assets ON assets.id=assignments.asset_id JOIN accounts ON accounts.id=assignments.account_id
                            WHERE campaigns.environment='live' AND jobs.state='Verified' ORDER BY jobs.updated DESC LIMIT 100""")
            for post in history:
                observation=observations.get(post["id"])
                if observation and tags.intersection(detect_topics(post["title"]+" "+post["caption"])):
                    evidence.append({**post,"observation":observation["metrics"].get("reach"),
                                     "baseline_multiplier":observation["ratios"].get("historical_reach_multiplier")})
        else:
            evidence=rows(c,"""SELECT intel_posts.id,intel_posts.title,intel_posts.caption,COUNT(intel_messages.id) interactions
                    FROM intel_posts LEFT JOIN intel_threads ON intel_threads.post_id=intel_posts.id
                    LEFT JOIN intel_messages ON thread_id=intel_threads.id WHERE (? IS NULL OR intel_posts.run_id=?)
                    GROUP BY intel_posts.id ORDER BY intel_posts.rowid DESC LIMIT 100""",(rid,rid))
            evidence=[record for record in evidence if tags.intersection(detect_topics(record["title"]+" "+record["caption"]))]
    hypothesis=None
    if matched or evidence:
        hypothesis=("Test a follow-up that answers a recorded audience question with a cited editorial source."
                    if env=="live" else "Test a follow-up that addresses a question or evidence gap from the earlier lab discussion.")
    return {"sources":matched,"observations":evidence[:8],"hypothesis":hypothesis,
            "engine":"deterministic","environment":env}


@bp.route("/system",methods=["GET","POST"])
def system():
    from .app import body
    with db(request.method=="POST") as c:
        if request.method=="POST":
            paused=body().get("paused")
            if type(paused) is not bool:
                raise Rejected("Send a boolean pause state.",400)
            set_setting(c,"intel_paused",int(paused))
        endpoint=provider()
        from urllib.parse import urlsplit
        return {"paused":setting(c,"intel_paused")=="1","model":configured(),"vision_model":configured(vision=True),
                "model_provider":"Codex CLI" if runtime_name()=="codex" else
                    urlsplit(endpoint[0]).hostname if endpoint and (configured() or configured(True)) else None,
                "model_default_budget":200000 if runtime_name()=="codex" else 30000 if configured() or configured(True) else 0,
                "model_minimum_budget":model_allowance(analysis=True),
                "storage":"SQLite","worker":setting(c,"intel_heartbeat"),"run_presets":sorted(PRESETS)}


@bp.get("/performance")
def performance():
    from .instagram_v2 import account_connection, capabilities, performance as provider_performance
    from .app import environment
    if environment()=="simulation":
        with db() as c:
            return {"experiments":experiment_list(c),"items":[],"accounts":[]}
    with db() as c:
        accounts=rows(c,"SELECT id,handle FROM accounts WHERE environment='live' ORDER BY handle")
        for account in accounts:
            account["capabilities"]=capabilities(account_connection(c,account["id"]))
            account["sync"]=one(c,"SELECT state,error,updated,due FROM intel_sync WHERE account_id=? AND mode='collect'",(account["id"],))
        return {"items":provider_performance(c,request.args.get("account")),"accounts":accounts}


@bp.post("/live-sync")
def live_sync():
    from .app import body, short
    from .instagram_v2 import queue
    with db(True) as c:
        return queue(c,short(body(),"account_id",100,required=True)),202


@bp.post("/conversations/<tid>/draft")
def draft_reply(tid):
    from .app import body, short
    from .instagram_v2 import account_connection, capabilities
    data=body()
    with db(True) as c:
        thread=one(c,"SELECT * FROM intel_threads WHERE id=? AND environment='live'",(tid,))
        if not thread:
            raise Rejected("Choose a genuine Instagram conversation.",404)
        question=one(c,"SELECT text FROM intel_messages WHERE thread_id=? AND direction='incoming' ORDER BY created DESC,rowid DESC LIMIT 1",(tid,))
        if not question:
            raise Rejected("This thread contains no incoming Instagram message.",409)
        text=short(data,"text",1000)
        if not text:
            terms=set(re.findall(r"\b[a-z0-9]{4,}\b",question["text"].casefold()))
            refs=rows(c,"SELECT id,topic,text,provenance FROM intel_knowledge WHERE environment='live' ORDER BY rowid DESC LIMIT 30")
            relevant=[r for r in refs if r["topic"].casefold() in terms]
            return {"suggestion":"Thanks for your question. We’ll verify the details and get back to you.",
                    "engine":"deterministic","references":relevant[:3],
                    "review":"Review the question and source references before making any factual claim."}
        account=account_connection(c,thread["account_id"])
        if thread["channel"]=="comment" and capabilities(account)["comments"]:
            raise Rejected(capabilities(account)["comments"],403)
        aid="agent-"+thread["account_id"]
        if not one(c,"SELECT id FROM agents WHERE id=?",(aid,)):
            intel.sync_agents(c)
        if one(c,"SELECT id FROM intel_messages WHERE thread_id=? AND state IN ('review','sending','reconcile')",(tid,)):
            raise Rejected("Resolve the pending reply in this conversation before creating another.",409)
        return {"id":intel.thread_message(c,tid,aid,"reply",text,"outgoing","review")},201


@bp.post("/conversations/<tid>/reply/<mid>")
def review_reply(tid,mid):
    from .app import body
    from .instagram_v2 import reviewed_comment
    action=body().get("action")
    if action=="reject":
        with db(True) as c:
            if not c.execute("""UPDATE intel_messages SET state='rejected' WHERE id=? AND thread_id=? AND state='review'
                            AND EXISTS (SELECT 1 FROM intel_threads WHERE id=? AND environment='live')""",(mid,tid,tid)).rowcount:
                raise Rejected("Choose a reply still awaiting review.",409)
        return {"state":"rejected"}
    if action!="approve-and-send":
        raise Rejected("Choose reject or explicitly approve and send.",400)
    return reviewed_comment(tid,mid)
