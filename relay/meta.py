"""Meta Instagram adapters for Unified Login and direct Instagram Login."""
import logging
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlencode, urlparse

import httpx

from .db import load, now, stamp
from .workflow import SCOPE, UNIFIED_SCOPE

BASIC = "instagram_business_basic"
INSIGHTS = "instagram_business_manage_insights"
UNIFIED_BASIC = "instagram_basic"
UNIFIED_INSIGHTS = "instagram_manage_insights"
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

def login_method():
    return os.getenv("META_LOGIN_METHOD","instagram")

def granted_publish_scope(method):
    return UNIFIED_SCOPE if method=="unified" else SCOPE

class ProviderError(Exception):
    def __init__(self, message, transient=False, uncertain=False, diagnostics=None):
        super().__init__(message)
        self.transient = transient
        self.uncertain = uncertain
        self.diagnostics = diagnostics or {}

def cipher():
    from cryptography.fernet import Fernet
    return Fernet(os.environ["META_TOKEN_KEY"].encode())

def configured():
    if not all(os.getenv(k) for k in ("META_APP_ID","META_APP_SECRET","META_REDIRECT_URI","META_TOKEN_KEY","META_GRAPH_VERSION")):
        return False
    if login_method() not in ("instagram","unified"):
        return False
    if login_method()=="unified" and not os.getenv("META_CONFIG_ID","").isdigit():
        return False
    try:
        redirect=urlparse(os.environ["META_REDIRECT_URI"])
        if redirect.scheme!="https" or not redirect.hostname or redirect.username or redirect.password or redirect.query or redirect.fragment:
            return False
    except ValueError:
        return False
    if not re.fullmatch(r"v\d+\.\d+",os.environ["META_GRAPH_VERSION"]):
        return False
    try:
        cipher()
    except (ImportError,ValueError):
        return False
    return True

def authorize_url(state):
    if login_method()=="unified":
        return "https://www.facebook.com/dialog/oauth?"+urlencode({
            "client_id":os.environ["META_APP_ID"],
            "config_id":os.environ["META_CONFIG_ID"],
            "redirect_uri":os.environ["META_REDIRECT_URI"],
            "response_type":"code","display":"popup","override_default_response_type":"true","prompt":"login","state":state})
    scopes=[BASIC,SCOPE]
    if os.getenv("META_REQUEST_INSIGHTS")=="1":
        scopes.append(INSIGHTS)
    return "https://www.instagram.com/oauth/authorize?"+urlencode({
        "client_id":os.environ["META_APP_ID"],"redirect_uri":os.environ["META_REDIRECT_URI"],
        "response_type":"code","scope":",".join(scopes),"state":state,"enable_fb_login":"0"})

def error_diagnostics(detail,status,token,params,data):
    known=[token,os.getenv("META_APP_SECRET")]
    for fields in (params,data):
        if isinstance(fields,dict):
            known.extend(fields.get(key) for key in ("access_token","input_token","client_secret","code","image_url","video_url"))
    record={"http_status":status}
    for field in ("code","error_subcode","is_transient"):
        value=detail.get(field)
        if type(value) is (bool if field=="is_transient" else int):
            record[field]=value
    trace=detail.get("fbtrace_id")
    if isinstance(trace,str) and re.fullmatch(r"[A-Za-z0-9_-]{5,100}",trace):
        record["fbtrace_id"]=trace
    for field in ("type","message","error_user_title","error_user_msg"):
        value=detail.get(field)
        if not isinstance(value,str):
            continue
        for item in known:
            if isinstance(item,str) and item:
                value=value.replace(item,"[redacted]")
        value=re.sub(r"https?://[^\s<>]+","[URL redacted]",value,flags=re.I)
        value=re.sub(r"(?i)\b(?:access_token|input_token|client_secret|sig|x-amz-signature)=\S+","[redacted]",value)
        value=re.sub(r"(?i)\bbearer\s+[^\s,;]+","Bearer [redacted]",value)
        record[field]=" ".join(value.split())[:600]
    if record.get("error_subcode")==2207052:
        record["remediation"]="Verify the signed JPEG is reachable without cookies and restore the HTTPS media origin if it is down."
    elif record.get("code")==9004:
        record["remediation"]="Check whether Meta can fetch the signed JPEG and verify that the response contains a valid Instagram image."
    return record

def request(method,url,token=None,params=None,data=None,uncertain=False):
    try:
        response=httpx.request(method,url,params=params,data=data,headers={"Authorization":"Bearer "+token} if token else None,timeout=12)
        body=response.json()
    except (httpx.HTTPError,ValueError):
        raise ProviderError("Meta response unavailable.",transient=True,uncertain=uncertain) from None
    if not isinstance(body,dict) or response.status_code>=400 or "error" in body or "error_type" in body:
        detail=body.get("error",{}) if isinstance(body,dict) else {}
        detail=detail if isinstance(detail,dict) else {}
        code=detail.get("code")
        if type(code) is not int:
            code=response.status_code
        retry=response.status_code in (429,500,502,503,504) or detail.get("is_transient") is True
        information=error_diagnostics(detail,response.status_code,token,params,data)
        explanation=information.get("error_user_msg") or information.get("message")
        message=f"Meta rejected the request (code {code})."
        if explanation:
            message+=" "+explanation
        raise ProviderError(message,retry,uncertain and response.status_code>=500,information)
    return body

def graph(method,path,token,params=None,data=None,uncertain=False,*,login="instagram"):
    host="graph.facebook.com" if login=="unified" else "graph.instagram.com"
    return request(method,f"https://{host}/{os.environ['META_GRAPH_VERSION']}/{path.lstrip('/')}",token,params,data,uncertain)

def exchange(code):
    token=request("POST","https://api.instagram.com/oauth/access_token",data={
        "client_id":os.environ["META_APP_ID"],"client_secret":os.environ["META_APP_SECRET"],
        "grant_type":"authorization_code","redirect_uri":os.environ["META_REDIRECT_URI"],"code":code})
    short=token.get("access_token")
    if not short:
        raise ProviderError("Meta did not return an access token.")
    scopes=token.get("permissions",[])
    if isinstance(scopes,str):
        scopes=[v.strip() for v in scopes.split(",")]
    if not isinstance(scopes,list) or BASIC not in scopes:
        raise ProviderError("Meta did not confirm basic account permission.")
    long=request("GET","https://graph.instagram.com/access_token",params={
        "grant_type":"ig_exchange_token","client_secret":os.environ["META_APP_SECRET"],"access_token":short})
    access=long.get("access_token")
    expires=long.get("expires_in")
    if not access or not isinstance(expires,int) or expires<=0:
        raise ProviderError("Meta did not confirm a long-lived connection.")
    identity=graph("GET","me",access,params={"fields":"user_id,username,account_type,followers_count"})
    external=str(identity.get("user_id") or token.get("user_id") or "")
    if not re.fullmatch(r"\d+",external) or not identity.get("username"):
        raise ProviderError("Meta did not verify the professional account.")
    return identity, external, scopes, cipher().encrypt(access.encode()), stamp(expires)

def unified_api(path,access,params=None):
    return graph("GET",path,access,params=params,login="unified")

def connection_expiry(debug,exchange_result):
    timestamps=[]
    for key in ("expires_at","data_access_expires_at"):
        value=debug.get(key)
        if type(value) is int and value>0:
            try:
                timestamps.append(datetime.fromtimestamp(value,timezone.utc).replace(microsecond=0))
            except (ValueError,OverflowError,OSError):
                raise ProviderError("Meta returned an invalid token expiration.") from None
    lifetime=exchange_result.get("expires_in")
    if type(lifetime) is int and lifetime>0:
        try:
            timestamps.append(now(lifetime))
        except OverflowError:
            raise ProviderError("Meta returned an invalid token lifetime.") from None
    if not timestamps:
        if debug.get("expires_at")==0 or lifetime==0:
            return "9999-12-31T23:59:59+00:00"
        raise ProviderError("Meta did not confirm the token lifetime.")
    earliest=min(timestamps)
    if earliest<=now():
        raise ProviderError("Meta returned an expired access token.")
    return earliest.isoformat()

def assigned_instagram_accounts(access):
    params={"fields":"id,username","limit":100}
    for _ in range(10):
        page=unified_api("me/assigned_instagram_accounts",access,params)
        profiles=page.get("data")
        if not isinstance(profiles,list):
            raise ProviderError("Meta did not return the shared Instagram accounts.")
        yield from (profile for profile in profiles if isinstance(profile,dict))
        paging=page.get("paging",{})
        after=paging.get("cursors",{}).get("after")
        if not paging.get("next") or not after:
            return
        params={**params,"after":after}

def exchange_unified(code):
    app_id=os.environ["META_APP_ID"]
    secret=os.environ["META_APP_SECRET"]
    result=unified_api("oauth/access_token",None,{"client_id":app_id,"client_secret":secret,
        "redirect_uri":os.environ["META_REDIRECT_URI"],"code":code})
    access=result.get("access_token")
    if not isinstance(access,str) or not access:
        raise ProviderError("Meta did not return a Unified Login access token.")
    token=unified_api("debug_token",app_id+"|"+secret,{"input_token":access}).get("data",{})
    if not isinstance(token,dict) or token.get("is_valid") is not True or str(token.get("app_id"))!=app_id:
        raise ProviderError("Meta could not verify the Unified Login token for this app.")
    scopes=token.get("scopes")
    if not isinstance(scopes,list) or not all(isinstance(scope,str) for scope in scopes) or UNIFIED_BASIC not in scopes:
        raise ProviderError("Meta did not grant instagram_basic. Check the login configuration.")
    expiry=connection_expiry(token,result)
    portfolio=unified_api("me",access,{"fields":"client_business_id"})
    business_id=str(portfolio.get("client_business_id",""))
    if not business_id.isdigit():
        raise ProviderError("Meta did not return a business portfolio ID.")
    target=os.getenv("META_EXPECTED_IG_USERNAME","").strip().lstrip("@").casefold()
    selected={}
    for profile in assigned_instagram_accounts(access):
        external=str(profile.get("id",""))
        username=profile.get("username")
        if external.isdigit() and isinstance(username,str) and username.strip() and (not target or username.casefold()==target):
            selected[external]=username
    if not selected:
        raise ProviderError("Meta did not share the expected Instagram account. Check the selected business portfolio and account.")
    encrypted=cipher().encrypt(access.encode())
    allowed={UNIFIED_BASIC,UNIFIED_SCOPE,UNIFIED_INSIGHTS,"instagram_manage_comments","instagram_manage_messages"}
    targets_by_scope={}
    for grant in token.get("granular_scopes") or []:
        if isinstance(grant,dict) and grant.get("scope") in allowed and isinstance(grant.get("target_ids"),list):
            targets_by_scope.setdefault(grant["scope"],set()).update(map(str,grant["target_ids"]))
    connections=[]
    for external,username in selected.items():
        granted={scope for scope in set(scopes)&allowed if not targets_by_scope.get(scope)
                 or targets_by_scope[scope].intersection((external,business_id))}
        if UNIFIED_BASIC in granted:
            profile={"username":username,"business_id":business_id,"config_id":os.environ["META_CONFIG_ID"]}
            connections.append((profile,external,sorted(granted),encrypted,expiry))
    if not connections:
        raise ProviderError("Meta did not grant profile access for the selected Instagram accounts.")
    return connections

def exchange_accounts(code):
    return exchange_unified(code) if login_method()=="unified" else [exchange(code)]

def account_profile(account,connection):
    access=credential(connection)
    if connection["login_method"]=="unified":
        profile=unified_api(account["external_id"],access,{"fields":"id,username,followers_count"})
        if str(profile.get("id"))!=account["external_id"]:
            raise ProviderError("Meta could not verify access to this Instagram account.")
        return profile
    return graph("GET","me",access,params={"fields":"user_id,username,followers_count"})

def credential(connection):
    return cipher().decrypt(connection["token"]).decode()

def create_container(account,token,url,caption,*,login="instagram"):
    body=graph("POST",account+"/media",token,data={"image_url":url,"caption":caption},login=login)
    if not str(body.get("id","")).isdigit():
        raise ProviderError("Meta did not confirm a media container.")
    return str(body["id"])

def format_container(account,token,fields,*,login="instagram"):
    response=graph("POST",account+"/media",token,data=fields,login=login)
    container=str(response.get("id",""))
    if not container.isdecimal():
        raise ProviderError("Meta did not confirm a media container.")
    return container


def container_status(container,token,*,login="instagram"):
    body=graph("GET",container,token,params={"fields":"status_code"},login=login)
    return body.get("status_code")

def publish(account,token,container,*,login="instagram"):
    body=graph("POST",account+"/media_publish",token,data={"creation_id":container},uncertain=True,login=login)
    if not str(body.get("id","")).isdigit():
        raise ProviderError("Meta did not confirm the external media ID.",uncertain=True)
    return str(body["id"])

def verify(media,token,connection):
    login=connection["login_method"]
    body=graph("GET",media,token,params={"fields":"id,permalink"},login=login)
    if str(body.get("id"))!=media:
        raise ProviderError("Meta did not verify the published media ID.",uncertain=True)
    if (UNIFIED_INSIGHTS if login=="unified" else INSIGHTS) not in load(connection["scopes"]):
        return {}
    try:
        data=graph("GET",media+"/insights",token,params={"metric":"reach,total_interactions,views"},login=login).get("data",[])
    except ProviderError:
        return {}
    return {m["name"]:m["values"][0]["value"] for m in data
            if m.get("name") in ("reach","total_interactions","views") and m.get("values") and isinstance(m["values"][0].get("value"),int)}
