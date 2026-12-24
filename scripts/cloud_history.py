"""Export selected live records only. Import into a fresh, publishing-disabled Relay workspace."""
import hashlib
import json
import os
import sqlite3
import sys
import zipfile
from pathlib import Path

live="select id from campaigns where environment='live'"
items=f"select item_id from story_comments where campaign_id in ({live})"
assets=f"""select asset_id from campaign_assets where campaign_id in ({live})
union select asset_id from assignments where campaign_id in ({live})
union select asset_id from story_posts where campaign_id in ({live})"""
filters={
 'brands':f'id in (select brand_id from campaigns where id in ({live}))',
 'accounts':"environment='live'",'assets':f'id in ({assets})',
 **{t:f'campaign_id in ({live})' for t in 'selections campaign_assets runs approvals assignments jobs events story_posts story_comments'.split()},
 'campaigns':"environment='live'",'steps':f'run_id in (select id from runs where campaign_id in ({live}))',
 'metrics':"source='live'",'attempts':f'job_id in (select id from jobs where campaign_id in ({live}))',
 'story_links':f'assignment_id in (select id from assignments where campaign_id in ({live}))',
 'engagement_items':f'id in ({items})','engagement_posts':f'id in (select post_id from engagement_items where id in ({items}))'
}

def export(root,path):
    with sqlite3.connect((root/'relay.sqlite').resolve().as_uri()+'?mode=ro',uri=True) as c:
        c.row_factory=sqlite3.Row
        c.execute('begin')
        data={t:list(map(dict,c.execute(f'select * from {t} where {where}'))) for t,where in filters.items()}
    for a in data['accounts']: a['status']='Disconnected'
    for cp in data['campaigns']:
        if cp['state'] in ('Running','Scheduled','Planning'):cp['state']='Paused'
    for job in data['jobs']:
        if job['state']=='Processing':job['state']='Unknown outcome'
        if job['state'] in ('Scheduled','Queued','Retry scheduled'):
            job.update(state='Blocked',error='Unsent at migration. Review before creating a new schedule.')
        job['lease']=None
    for r in data['runs']:
        if r['status']=='Queued':r['status']='Superseded'
    for row in data['attempts']:row['diagnostics']=None
    for row in data['events']:row.pop('id')
    for row in data['story_comments']:
        if not row['item_id']:row['approved']=0
    for row in data['engagement_posts']:row.update(watched=0,auto_reply=0)
    for row in data['engagement_items']:
        if row['status'] not in ('Sent','Skipped','Failed'):row.update(status='Skipped',auto=0)
    with zipfile.ZipFile(path,'x',zipfile.ZIP_DEFLATED) as z:
        z.writestr('records.json',json.dumps(data))
        for a in data['assets']:
            name=a['file']
            if Path(name).name!=name:raise ValueError('Invalid filename')
            z.write(root/'media'/name,name)
    print({t:len(v) for t,v in data.items()})

def restore(root,path):
    if not (root/"relay.sqlite").is_file():raise RuntimeError("Initialize the workspace first")
    if os.getenv('META_LIVE_ENABLED')!='0':raise RuntimeError('Disable live publishing first')
    with zipfile.ZipFile(path) as z, sqlite3.connect(root/'relay.sqlite',timeout=20) as c:
        data=json.loads(z.read('records.json'))
        if set(data)!=set(filters):raise ValueError('Unexpected tables')
        c.execute('pragma foreign_keys=on')
        c.execute('begin immediate')
        c.execute('pragma defer_foreign_keys=on')
        for t in (*filters,'connections'):
            if c.execute(f'select 1 from {t} limit 1').fetchone():raise RuntimeError('Destination contains '+t)
        for t,records in data.items():
            cols=[v[1] for v in c.execute(f'pragma table_info({t})') if not (t=='events' and v[1]=='id')]
            c.executemany(f"insert into {t} ({','.join(cols)}) values ({','.join('?' for _ in cols)})",[[r[k] for k in cols] for r in records])
        if c.execute('pragma foreign_key_check').fetchall():raise ValueError('Dangling references')
        for a in data['assets']:
            name=a['file']
            if Path(name).name!=name:raise ValueError('Invalid filename')
            dest=root/'media'/name
            payload=z.read(name)
            if not dest.exists():
                with dest.open('xb') as f:f.write(payload)
            if dest.read_bytes()!=payload:raise RuntimeError('Media mismatch')
            if os.getuid()==0:os.chown(dest,10001,-1)
        seq=max(int(x['id'].split('-')[1]) for x in data['campaigns'])
        c.execute("insert or replace into settings values ('sequence',?)",(str(seq),))
        print('Integrity',c.execute('pragma integrity_check').fetchone(),len(data['campaigns']),'campaigns')
if __name__=='__main__':
    os.umask(0o077)
    op,root,path=sys.argv[1:]
    print('Starting',op)
    if op=='export':export(Path(root),path)
    elif op=='restore':restore(Path(root),path)
    else:raise SystemExit('Use export or restore')
    print(hashlib.sha256(Path(path).read_bytes()).hexdigest())
