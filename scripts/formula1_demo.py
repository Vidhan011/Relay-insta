"""Start the TAG Heuer storyboard in a dedicated local simulation with no live providers."""

import argparse
import os
from pathlib import Path
import signal
import subprocess
import sys
from datetime import date, timedelta

ROOT = Path(__file__).resolve().parents[1]
EXPORT = ROOT / "exports" / "tag-heuer"
DATA = ROOT / "data" / "demos" / "formula-1"
NAME = "Formula 1 · Track to Wrist"


def prepare(app, new=False):
    from relay.db import db, one, stamp

    client = app.test_client()
    headers = {"X-Relay-Action": "1"}

    def post(path, **args):
        res = client.post("/api/v1" + path, headers=headers, **args)
        if res.status_code not in (200, 201):
            raise RuntimeError(f"{path} failed: {res.json}")
        return res.json

    with db(True) as c:
        if one(c, "SELECT id FROM accounts WHERE environment='live'"):
            raise RuntimeError("The demo requires a simulation-only database.")
        previous = one(c, """SELECT id FROM campaigns WHERE name=? AND environment='simulation'
                             AND archived=0 ORDER BY created DESC LIMIT 1""", (NAME,))
        if previous and not new:
            return previous["id"]
        for aid, handle in (("sim-f1-author", "llama_demo_sim"), ("sim-f1-comment", "thatldragoguy")):
            c.execute("""INSERT OR IGNORE INTO accounts(id,environment,handle,name,market,category,language,
                         followers,reach,fee,status,kind) VALUES (?,'simulation',?,?,'Mumbai','Luxury Watches',
                         'English',0,0,0,'Ready','Brand-owned')""", (aid, handle, "Simulation · " + handle))
        brand = one(c, "SELECT id FROM brands WHERE name='TAG Heuer'")["id"]

    caption = (EXPORT / "caption.txt").read_text().strip()
    comment = (EXPORT / "comment.txt").read_text().strip()
    disclosure = "Independent campaign concept · Simulation only"
    # The local demo uses a 30-day media window. The photo licenses are recorded in the export.
    window = (date.today() + timedelta(days=30)).isoformat()
    creatives = []
    for name, file in (("Track to Wrist · Feed", "Formula-1-feed.jpg"), ("Track to Wrist · Film", "Track-to-Wrist.mp4")):
        with (EXPORT / file).open("rb") as source:
            asset = post("/assets/upload", data={
                "brand_id": brand, "file": (source, file), "name": name, "caption": caption,
                "rights_basis": "licensed", "rights_until": window, "disclosure": disclosure})
        creatives.append(asset["id"])

    campaign = post("/campaigns", json={
        "brand_id": brand, "environment": "simulation", "name": NAME, "objective": "Product education",
        "brief": "Trace the yellow chronograph hand from track to wrist.",
        "budget": 0, "asset_ids": creatives,
        "options": {"product": "TAG Heuer Formula 1 Red Bull Racing Special Edition", "creator_fee": 0,
                    "rights_confirmed": True, "required_disclosure": disclosure}})
    path = "/campaigns/" + campaign["id"] + "/story"
    card = post(path, json={"kind": "post", "action": "generate", "account_id": "sim-f1-author",
                            "asset_id": creatives[0], "due": stamp(7200),
                            "post_writer": {"mode": "template", "instructions": caption.replace("TAG Heuer", "{brand}")}})
    post(path, json={"kind": "comment", "post_id": card["id"], "text": comment, "commenter_id": "sim-f1-comment",
                     "due": stamp(8100), "approved": False})
    return campaign["id"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--new", action="store_true", help="Create a fresh draft beside the saved run")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    from e2e.relay_server import hermetic_env
    env = hermetic_env(DATA, args.port)
    os.environ.clear()
    os.environ.update(env)
    from flask import send_from_directory
    from relay.app import create_app
    from waitress import serve

    app = create_app()

    @app.get("/demo/<filename>")
    def demo(filename):
        return send_from_directory(EXPORT, filename)

    cid = prepare(app, args.new)
    print(f"Simulation at http://127.0.0.1:{args.port}/#/campaigns/{cid}", flush=True)
    worker = subprocess.Popen([sys.executable, "-m", "relay.worker"], cwd=ROOT, env=env)
    try:
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        serve(app, host="127.0.0.1", port=args.port)
    finally:
        worker.terminate()
        worker.wait(timeout=10)


if __name__ == "__main__":
    main()
