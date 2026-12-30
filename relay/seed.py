import os
import random

from PIL import Image, ImageDraw, ImageFont

from .db import MEDIA, db, dump, emit, migrate, one, set_setting, stamp

MARKETS = ["Mumbai", "Delhi NCR", "Bengaluru", "Pune", "Hyderabad", "Chennai", "Kolkata", "Ahmedabad", "Chandigarh", "Jaipur"]
CATEGORIES = ["Lifestyle", "Luxury Watches", "Technology", "Fashion", "Automotive", "Travel", "Food", "Culture"]
GIVEN = ["Aarav", "Aditi", "Ananya", "Dev", "Ira", "Kabir", "Kiara", "Meera", "Mira", "Neel", "Rhea", "Rohan", "Siya", "Tara", "Veer"]
FAMILY = ["Mehta", "Kapoor", "Rao", "Nair", "Shah", "Sethi", "Kapadia", "Bose", "Jain", "Iyer", "Sen", "Ahuja", "Joshi", "Bhat", "Desai", "Gill", "Basu"]
PROJECTS = [
    ("01", "TAG Heuer", "Carrera India Launch", "Product launch", "Running", 185000000, "#b7f36b"),
    ("02", "Tata Motors", "Electric City Stories", "Brand awareness", "Scheduled", 96000000, "#78a9ed"),
    ("03", "Nicobar", "The Summer Edit", "Creator partnerships", "Awaiting Approval", 42500000, "#e5a766"),
    ("04", "Aesop", "A Ritual in Motion", "Product education", "Completed", 78000000, "#8b9da6"),
    ("05", "TAG Heuer", "Precision in Motion", "Brand awareness", "Running", 115000000, "#b7f36b"),
]

def artwork(key, brand, name, accent):
    image = Image.new("RGB", (960, 600), "#11171c")
    draw = ImageDraw.Draw(image)
    for x in range(0, 960, 40):
        draw.line((x, 0, x, 600), fill="#222b30")
    for y in range(0, 600, 40):
        draw.line((0, y, 960, y), fill="#222b30")
    for radius in (185, 141, 97):
        draw.ellipse((735-radius, 290-radius, 735+radius, 290+radius), outline=accent, width=2)
    draw.line([(485, 290), (640, 290), (735, 193), (735, 290), (832, 290)], fill=accent, width=4)
    draw.text((62, 74), brand.upper(), fill=accent, font=ImageFont.load_default(size=31))
    draw.text((62, 330), name, fill="#edf0f4", font=ImageFont.load_default(size=46))
    draw.text((64, 525), "RELAY   /   SIMULATION CREATIVE", fill="#a2afb2", font=ImageFont.load_default(size=18))
    image.save(MEDIA / f"sample-{key}.jpg", quality=90)

def seed():
    migrate()
    if os.getenv("RELAY_SEED_DEMO", "0" if os.getenv("BROWSERLESS_TOKEN") else "1") == "0":
        return
    with db(True) as c:
        seed_records(c)

def seed_records(c):
    if one(c, "SELECT id FROM accounts WHERE id='sim-001'"):
        return
    rng = random.Random(208)
    for i in range(250):
        name = f"{GIVEN[i % 15]} {FAMILY[i // 15]}"
        category = CATEGORIES[i % len(CATEGORIES)]
        followers = rng.randrange(8_000, 430_000, 100)
        kind = "Publication" if i % 13 == 0 else "Brand-owned" if i % 19 == 0 else "Creator"
        if kind == "Publication":
            name = f"{MARKETS[i % 10]} {['Journal','Edition','Review'][i % 3]} {i + 1}"
        c.execute("INSERT INTO accounts(id,environment,handle,name,market,category,language,followers,reach,fee,status,kind) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (f"sim-{i+1:03}", "simulation", name.lower().replace(" ", "."), name, MARKETS[i % 10], category,
                   ["English", "Hindi", "English", "Marathi", "Telugu", "Tamil", "Bengali", "Gujarati", "Punjabi", "Hindi"][i % 10],
                   followers, followers*23//100, rng.randrange(5500, 29000, 500)*100,
                   "Expired" if i in (41,80,143,218) else "Review" if i % 22 == 0 else "Ready",kind))
    for category in CATEGORIES:
        group = f"group-{CATEGORIES.index(category)}"
        c.execute("INSERT OR IGNORE INTO groups VALUES (?,?,?)",(group,category,stamp()))
        c.execute("INSERT INTO group_members SELECT ?,id FROM accounts WHERE environment='simulation' AND category=?",(group,category))
    for index,(key, brand, name, objective, state, budget, color) in enumerate(PROJECTS):
        bid, aid, cid, rid = f"brand-{brand.lower().replace(' ','-')}", f"asset-{key}", f"RLY-{240+int(key):03}", f"run-{key}"
        c.execute("INSERT OR IGNORE INTO brands VALUES (?,?,?,?)", (bid,brand,"Use approved claims and a visible sponsorship disclosure.",stamp()))
        artwork(key, brand, name, color)
        c.execute("INSERT OR IGNORE INTO assets(id,brand_id,name,media_type,file,status,caption,disclosure,rights_until,version_of,width,height,created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (aid,bid,f"{name} · Key visual","image/jpeg",f"sample-{key}.jpg","Approved",name+" — campaign preview","#ad",None,None,960,600,stamp()))
        c.execute("INSERT INTO campaigns VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (cid,bid,"simulation",name,objective,f"Introduce {name} to relevant creator audiences in India.",dump({"markets":["Mumbai","Delhi NCR"]}),
                   budget,"INR",stamp(-28*86400),stamp(12*86400),state,dump({}),0,stamp(-29*86400),stamp(-index*7200)))
        c.execute("INSERT INTO campaign_assets VALUES (?,?)",(cid,aid))
        count = [87,64,24,53,58][index]
        available = [f"sim-{i+1:03}" for i in range(250) if i % 22 and i not in (41,80,143,218)]
        selected = rng.sample(available,count)
        plan = {"count":count,"committed":count*1250000,"remaining":budget-count*1250000,"blockers":[],"advice":"Observed audience attributes guide creator selection. Organic reach is an estimate."}
        c.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?)",(rid,cid,1,"Completed","{}",dump(plan),stamp(-28*86400)))
        c.execute("INSERT INTO approvals VALUES (?,?,?,?,?,?,?)",(f"approval-{key}",cid,rid,"Pending" if index==2 else "Approved",stamp(-86400),None if index==2 else stamp(-86400),"Demo operator" if index!=2 else None))
        for step, (agent, detail) in enumerate([("Campaign Strategy",objective),("Audience Intelligence","Selected creator markets in India"),("Creator Matching",f"{count} eligible accounts"),("Creative Intelligence","Approved key visual"),("Budget & Resources","Validated creator fees"),("Compliance & Approval","Disclosure and permissions checked")],1):
            c.execute("INSERT INTO steps VALUES (?,?,?,?,?)",(rid,step,agent,"Completed",dump({"summary":detail})))
        for j, account in enumerate(selected):
            ass, job = f"assignment-{key}-{j}", f"job-{key}-{j}"
            due = stamp((2+j%5)*86400) if index in (1,2) or (index in (0,4) and j >= (61 if index==0 else 35)) else stamp(-((j*11+index*3)%28)*86400)
            c.execute("INSERT INTO selections VALUES (?,?)",(cid,account))
            c.execute("INSERT INTO assignments VALUES (?,?,?,?,?,?,?,?)",(ass,rid,cid,account,aid,1250000,"Image",due))
            if index == 2:
                continue
            done = due <= stamp()
            c.execute("INSERT INTO jobs(id,assignment_id,campaign_id,state,due,attempt,lease,external_id,container_id,error,updated) VALUES (?,?,?,?,?,?,?,?,?,?,?)",(job,ass,cid,"Verified" if done else "Scheduled",due,int(done),None,"sim-media-"+job if done else None,None,None,due))
            if done:
                c.execute("INSERT INTO attempts(job_id,number,started,completed,result,error) VALUES (?,?,?,?,?,?)",(job,1,due,due,"Verified",None))
                impressions = rng.randint(5400,25900) + (28-((j*11+index*3)%28))*360
                for metric,value in (("impressions",impressions),("engagements",impressions*47//1000),("reach",impressions*82//100)):
                    c.execute("INSERT INTO metrics VALUES (?,?,?,?,?)",(job,metric,value,"simulation",due))
    for age,kind,message,cid,severity in [
        (46,"plan","Orchestration plan validated","RLY-243","info"),
        (34,"schedule","64 publications scheduled","RLY-242","info"),
        (19,"approval","Creative approval requested","RLY-243","warning"),
        (8,"publish","Publication verified","RLY-241","success"),
        (3,"system","Simulation workspace is ready",None,"info")]:
        c.execute("INSERT INTO events(campaign_id,kind,severity,message,created) VALUES (?,?,?,?,?)",(cid,kind,severity,message,stamp(-age*60)))
    set_setting(c,"failure_count","0")
    set_setting(c,"failure_kind","transient")
    emit(c,"seed","250 fictional distribution accounts initialized")
