"""Record Relay's local delivery state without contacting Instagram or running jobs."""
import argparse
import csv
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sample(db, campaign):
    db.execute("BEGIN")
    try:
        def query(sql):
            return [dict(row) for row in db.execute(sql, (campaign,))]

        state, = query("SELECT state FROM campaigns WHERE id=? AND environment='live'")
        accounts = query("""
            WITH roles(id,role) AS (
              SELECT account_id,'publisher' FROM story_posts WHERE campaign_id=:id
              UNION SELECT commenter_id,'commenter' FROM story_comments WHERE campaign_id=:id
              UNION SELECT account_id,'selected' FROM selections WHERE campaign_id=:id)
            SELECT handle, role, status, login_method IS NOT NULL AS connection_saved,
                   coalesce(refresh_error,'') != '' AS refresh_issue
            FROM roles JOIN accounts a ON roles.id=a.id
            LEFT JOIN connections c ON a.id=c.account_id ORDER BY role,handle""")
        jobs = query("SELECT id,state,attempt,updated FROM jobs WHERE campaign_id=? ORDER BY id")
        comments = query("""SELECT s.id,s.approved,e.status FROM story_comments s
            LEFT JOIN engagement_items e ON e.id=s.item_id WHERE s.campaign_id=? ORDER BY s.id""")
        metrics = query("""SELECT job_id,name,value,observed FROM metrics JOIN jobs ON jobs.id=job_id
            WHERE campaign_id=? AND source='live' ORDER BY job_id,name""")
        return dict(state=state['state'], accounts=accounts, jobs=jobs, comments=comments, metrics=metrics)
    finally:
        db.rollback()


def monitor(db, campaign, directory):
    directory.mkdir(parents=True, exist_ok=True)
    log = directory / 'observations.csv'
    start = time.time()
    if log.exists() and log.stat().st_size:
        with log.open(newline="") as stream:
            first = next(csv.DictReader(stream), None)
            if first:
                start = datetime.fromisoformat(first["utc"]).timestamp()
    deadline = start + 86400
    while True:
        now = time.time()
        row = dict(utc=datetime.fromtimestamp(now, timezone.utc).isoformat(timespec='seconds'))
        try:
            row.update(sample(db, campaign), error='')
        except sqlite3.Error as exc:
            row.update(error=str(exc))
        with log.open('a', newline='') as stream:
            writer = csv.DictWriter(stream, ['utc','state','accounts','jobs','comments','metrics','error'])
            if not stream.tell():
                writer.writeheader()
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v,list) else v
                             for k,v in row.items()})
        if now >= deadline:
            return
        time.sleep(max(0, min(3600, deadline-time.time())))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('campaign')
    args = parser.parse_args()
    if not args.campaign.startswith('RLY-') or not args.campaign[4:].isdigit():
        parser.error('Expected RLY- followed by a number')
    with sqlite3.connect((ROOT/'data/relay.sqlite').as_uri()+'?mode=ro', uri=True, timeout=15) as db:
        db.row_factory = sqlite3.Row
        monitor(db, args.campaign, ROOT/'data/observations'/args.campaign)
