"""RELAY's local stdio MCP server. Tool calls reuse the workspace API."""
import json
import re
import sys

from .app import app

PREFIX="/api/v1/intelligence"
IDENTIFIER=re.compile(r"[a-zA-Z0-9_-]{1,100}")
STRING={"type":"string"}
ENV={"type":"string","enum":["simulation","live"]}
LAB={"type":"string","pattern":"^[a-zA-Z0-9_-]{1,100}$"}


def tool(description,fields=None,required=(),write=False):
    return {"description":description,"inputSchema":{"type":"object","properties":fields or {},
            "required":list(required),"additionalProperties":False},
            "annotations":{"readOnlyHint":not write,"destructiveHint":False,"openWorldHint":False}}


TOOLS={
    "relay_status":tool("Read RELAY worker status and model configuration."),
    "relay_experiments":tool("List simulation experiments."),
    "relay_experiment":tool("Read an experiment’s agents, publications and queue.",{"experiment_id":LAB},("experiment_id",)),
    "relay_activity":tool("Read decisions, model names, durations, token counts and outputs for a simulation.",
                         {"experiment_id":LAB},("experiment_id",)),
    "relay_conversations":tool("Read the conversation records for a simulation.",{"experiment_id":LAB},("experiment_id",)),
    "relay_agents":tool("List workspace account agents. Defaults to simulation.",{"environment":ENV}),
    "relay_creatives":tool("List workspace creatives and metadata. Does not return file contents."),
    "relay_campaigns":tool("Read campaign state. Defaults to simulation.",{"environment":ENV}),
    "relay_create_experiment":tool("Create a paused simulation experiment.",
        {"name":STRING,"count":{"type":"integer","enum":[5,10,25,100,250]},"budget":{"type":"integer"},
         "token_budget":{"type":"integer"},"max_turns":{"type":"integer"},"categories":STRING},("name",),True),
    "relay_add_lab_post":tool("Add a post to an existing simulation. This action cannot publish externally.",
        {"experiment_id":LAB,"agent_id":LAB,"title":STRING,"caption":STRING,"asset_id":LAB},
        ("experiment_id","agent_id","title","caption"),True),
    "relay_control_experiment":tool("Start, pause or resume a queued simulation.",
        {"experiment_id":LAB,"action":{"type":"string","enum":["start","pause","resume"]}},
        ("experiment_id","action"),True),
}


def invoke(name,args):
    spec=TOOLS.get(name)
    if not spec or not isinstance(args,dict):
        raise ValueError("Unknown tool or invalid arguments.")
    schema=spec["inputSchema"]
    properties=schema["properties"]
    if set(args)-set(properties) or set(schema["required"])-set(args):
        raise ValueError("Unexpected or missing tool arguments.")
    for key,value in args.items():
        prop=properties[key]
        if type(value) is not {"string":str,"integer":int}[prop["type"]]:
            raise ValueError(f"Invalid type for {key}.")
        if ("enum" in prop and value not in prop["enum"]) or ("pattern" in prop and not IDENTIFIER.fullmatch(value)):
            raise ValueError(f"Invalid value for {key}.")
    rid=args.get("experiment_id")
    env=args.get("environment","simulation")
    method="GET"
    payload=None
    if name=="relay_status":
        path=PREFIX+"/system"
    elif name=="relay_agents":
        path=PREFIX+"/agents?environment="+env
    elif name=="relay_campaigns":
        path="/api/v1/campaigns?environment="+env
    elif name=="relay_creatives":
        path="/api/v1/assets"
    elif name=="relay_activity":
        path=PREFIX+"/activity?run="+rid
    elif name=="relay_conversations":
        path=PREFIX+"/conversations?environment=simulation&run="+rid
    elif name in ("relay_experiments","relay_create_experiment"):
        path=PREFIX+"/experiments"
        if name=="relay_create_experiment":
            method,payload="POST",args
    else:
        path=PREFIX+"/experiments/"+rid
        if name in ("relay_add_lab_post","relay_control_experiment"):
            path+="/posts" if name=="relay_add_lab_post" else "/control"
            method,payload="POST",{key:value for key,value in args.items() if key!="experiment_id"}
    # This executable is a local operator tool. No listener or remote auth bypass is registered.
    with app.test_client() as client:
        with client.session_transaction() as session:
            session["auth"]=True
        response=client.open(path,method=method,json=payload,headers={"X-Relay-Action":"1"})
    data=response.get_json()
    if response.status_code>=400:
        raise ValueError(data.get("error","RELAY rejected the request.") if isinstance(data,dict) else "RELAY rejected the request.")
    return data


def dispatch(method,params):
    if method=="initialize":
        requested=params.get("protocolVersion")
        return {"protocolVersion":requested if requested in ("2024-11-05","2025-03-26","2025-06-18","2025-11-25") else "2025-06-18",
                "capabilities":{"tools":{}},"serverInfo":{"name":"relay","version":"2.0.0"}}
    if method=="ping":
        return {}
    if method=="tools/list":
        return {"tools":[{"name":name,**spec} for name,spec in TOOLS.items()]}
    if method=="tools/call":
        try:
            data=invoke(params.get("name"),params.get("arguments",{}))
            return {"content":[{"type":"text","text":json.dumps(data,ensure_ascii=False)}]}
        except ValueError as error:
            return {"isError":True,"content":[{"type":"text","text":str(error)}]}
    raise LookupError("Method not found.")


def main():
    from .db import migrate
    migrate()
    for line in sys.stdin:
        message={}
        try:
            message=json.loads(line)
            if not isinstance(message,dict) or not isinstance(message.get("method"),str):
                raise TypeError
            if "id" not in message:
                continue
            result=dispatch(message["method"],message.get("params") or {})
            reply={"result":result}
        except LookupError:
            reply={"error":{"code":-32601,"message":"Method not found."}}
        except (ValueError,TypeError,AttributeError):
            reply={"error":{"code":-32600,"message":"Invalid MCP request."}}
        except Exception:
            app.logger.exception("RELAY MCP failed")
            reply={"error":{"code":-32603,"message":"RELAY MCP internal error."}}
        print(json.dumps({"jsonrpc":"2.0","id":message.get("id") if isinstance(message,dict) else None,**reply}),flush=True)


if __name__=="__main__":
    main()
