"""OpenAPI contract derived from the registered Flask routes."""
import re

ID={"type":"string","maxLength":100}
STRING={"type":"string"}
AMOUNT={"type":"integer","minimum":0,"description":"Amount in minor currency units."}
CAMPAIGN={
    "type":"object","required":["name","brand_id","objective","brief"],
    "properties":{
        "name":{"type":"string","maxLength":100},"brand_id":ID,"objective":STRING,"brief":{"type":"string","maxLength":6000},
        "environment":{"type":"string","enum":["simulation","live"],"default":"simulation"},"currency":{"type":"string","default":"INR"},
        "account_ids":{"type":"array","maxItems":250,"items":ID},"asset_ids":{"type":"array","maxItems":100,"items":ID},
        "starts":{"type":["string","null"],"description":"ISO local date or timezone-qualified ISO timestamp."},
        "ends":{"type":["string","null"],"description":"ISO local date or timezone-qualified ISO timestamp."},
        "budget":AMOUNT,"audience":{"type":"object","additionalProperties":{"type":"array","items":STRING}},
        "options":{"type":"object","properties":{"production":AMOUNT,"reserve":AMOUNT,"creator_fee":{"type":["integer","null"]},
          "required_disclosure":STRING,"publication_type":{"type":"string","enum":["sponsored","unpaid_editorial"]},"rights_confirmed":{"type":"boolean"},"editorial_confirmed":{"type":"boolean"},"partnership_required":{"type":"boolean"},"partnership_confirmed":{"type":"boolean"}}},
    },
}
ASSET_TERMS={"rights_basis":{"type":"string","enum":["unspecified","owned","licensed"]},
             "disclosure_mode":{"type":"string","enum":["required","not_applicable"]},
             "rights_until":{"type":"string"},"disclosure":STRING}
UPLOAD={"type":"object","required":["file"],"properties":{"file":{"type":"string","format":"binary"},"brand_id":ID,"name":STRING,"caption":STRING,**ASSET_TERMS}}

def spec(app,prefix):
    specs={}
    for route in app.url_map.iter_rules():
        if not route.rule.startswith(prefix):
            continue
        path=re.sub(r"<(?:\w+:)?(\w+)>",r"{\1}",route.rule)
        params=[{"in":"path","name":arg,"required":True,"schema":ID} for arg in sorted(route.arguments)]
        item=specs.setdefault(path,{})
        for method in sorted(route.methods-{"OPTIONS","HEAD"}):
            name=route.endpoint.replace("_"," ").capitalize()
            responses={"200":{"description":"Request completed"},"400":{"description":"Invalid input"},"401":{"description":"Authentication required"},"409":{"description":"Workflow precondition failed"}}
            op={"summary":name,"parameters":list(params),"responses":responses}
            if method=="GET":
                if route.endpoint in ("overview","campaigns","account_list","groups","events","jobs","runs","approval_list"):
                    op["parameters"].append({"in":"query","name":"environment","schema":{"type":"string","enum":["simulation","live"],"default":"simulation"}})
                if route.endpoint in ("overview","campaign_analytics"):
                    op["parameters"].append({"in":"query","name":"days","schema":{"type":"integer","minimum":1,"maximum":90,"default":30}})
                if route.endpoint=="report":
                    op["parameters"].append({"in":"query","name":"format","schema":{"type":"string","enum":["csv","html"]}})
            elif method in ("PATCH","POST"):
                op["parameters"].append({"in":"header","name":"X-Relay-Action","required":True,"schema":{"type":"string","const":"1"}})
                if route.endpoint=="upload":
                    content={"multipart/form-data":{"schema":UPLOAD}}
                    responses["201"]={"description":"Creative stored as a draft"}
                else:
                    schema=({"$ref":"#/components/schemas/CampaignInput"} if route.endpoint=="campaigns" else
                            {"type":"object","properties":CAMPAIGN["properties"]} if route.endpoint=="campaign_detail"
                            else {"type":"object","properties":ASSET_TERMS} if route.endpoint=="asset_profile"
                            else {"type":"object","additionalProperties":True})
                    if route.endpoint in ("verify_profile", "save_voice"):
                        fields = ["id"] if route.endpoint=="verify_profile" else ["account_id","niche","voice","audience"]
                        schema={"type":"object","required":fields,"properties":{k:STRING for k in fields}}
                    if route.endpoint in ("delete_campaigns", "cancel_selected_jobs"):
                        deleting = route.endpoint == "delete_campaigns"
                        fields = {"ids":{"type":"array","items":ID,"minItems":1,"maxItems":50000},
                                  "environment":{"enum":["simulation","live"]},
                                  "confirm":{"const":"DELETE" if deleting else "CANCEL"}}
                        if deleting:
                            fields["job_count"] = {"type":"integer","minimum":0}
                        schema = {"type":"object","required":list(fields),"properties":fields}
                    content={"application/json":{"schema":schema}}
                op["requestBody"]={"required":route.endpoint in ("upload","campaigns","campaign_detail","verify_profile","save_voice","delete_campaigns","cancel_selected_jobs"),"content":content}
            if route.endpoint=="campaign_action":
                for p in op["parameters"]:
                    if p["name"]=="action":
                        p["schema"]={"type":"string","enum":["generate-plan","request-approval","approve","schedule","start","pause","resume","cancel","archive","duplicate"]}
            item[method.lower()]=op
    return {"openapi":"3.1.0","info":{"title":"RELAY workspace API","version":"0.1.0"},"paths":specs,"components":{"schemas":{"CampaignInput":CAMPAIGN,"CreativeUpload":UPLOAD}}}
