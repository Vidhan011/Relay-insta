import {BulkActions,useSelection,cancellable} from './bulk-actions.jsx';
import {useRemember} from './common.jsx';
import React,{useEffect,useState} from 'react';
import { Activity, ArrowRight, ArrowUpRight, AudioLines, Boxes, CircleStop, Download, FlaskConical, GitFork, Globe, Instagram, Pause, Play, Plus, Radio, ShieldCheck, TriangleAlert, Zap } from 'lucide-react';
import { API, api, Badge, BrandIcon, Button, compact, DataTable, date, Definition, Drawer, Empty, Field, go, LinkButton, Load, Modal, money, number, PageHead, Pager, Panel, relative, SearchBox, Tabs, url, useData } from './common.jsx';
import { AgentSteps, BrandForm, JobRows, PlanSummary } from './campaigns.jsx';
import { Chart, EventList, StatGrid } from './overview.jsx';

export function Analytics({env,refresh}){
  const [days,setDays]=useRemember(env+':analytics:days',30),[campaign,setCampaign]=useState('');
  const all=useData(url('/analytics/overview?days='+days,env),refresh,2600);
  const specific=useData(campaign?'/analytics/campaigns/'+campaign+'?days='+days:null,refresh,2600);
  const data=campaign?specific.data:all.data;
  return <>
    <PageHead title="Analytics" description="Review publication results and recorded spend by campaign." actions={<><select value={campaign} onChange={e=>setCampaign(e.target.value)} aria-label="Analytics campaign"><option value="">All campaigns</option>{all.data?.campaigns.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select><select aria-label="Analytics range" value={days} onChange={e=>setDays(Number(e.target.value))}>{[7,30,90].map(n=><option key={n} value={n}>Last {n} days</option>)}</select></>}/>
    {!data?<Load error={all.error||specific.error}/>:<><StatGrid data={data}/><Chart key={env} data={data}/>
      <Panel title="Campaign reporting" subtitle={env==='simulation'?'Reports contain clearly labelled simulated data':'Metrics available through the connected provider'} className="section-gap">
        <DataTable columns={['Campaign','State','Verified','Recorded spend','Reports']}>{(all.data?.campaigns||data.campaigns).filter(c=>!campaign||campaign===c.id).map(c=><tr key={c.id}><td><a className="identity" href={'#/campaigns/'+c.id}><BrandIcon brand={c.brand}/><span><strong>{c.name}</strong><small>{c.brand} · {c.id}</small></span></a></td><td><Badge>{c.state}</Badge></td><td className="mono">{c.published}</td><td>{money(c.spend,c.currency,true)}</td><td><div className="inline"><LinkButton icon={Download} href={API+'/analytics/campaigns/'+c.id+'/export?format=csv'}>CSV</LinkButton><LinkButton href={API+'/analytics/campaigns/'+c.id+'/export'} target="_blank" rel="noreferrer">Report</LinkButton></div></td></tr>)}</DataTable>
      </Panel>
    </>}
  </>;
}

export function Execution({env,refresh,invalidate,toast,onJob}){
  const selection=useSelection();
  const jobs=useData(url('/jobs',env),refresh,1400),events=useData(url('/execution/events',env),refresh,1400), overview=useData(url('/analytics/overview',env),refresh,2100).data;
  const [query,setQuery]=useState(''),[status,setStatus]=useState(''),[page,setPage]=useState(1),[tab,setTab]=useRemember(env+':schedule:tab','Upcoming'),[fault,setFault]=useState('transient');
  const queued=['Scheduled','Queued','Processing','Retry scheduled'];
  const states=tab==='Event log'?['info','success','warning']:tab==='Upcoming'?queued:['Scheduled','Queued','Processing','Verified','Retry scheduled','Failed','Blocked','Cancelled','Unknown outcome'];
  const items=(jobs.data||[]).filter(j=>(tab!=='Upcoming'||queued.includes(j.state))&&(!status||j.state===status)&&[j.handle,j.id,j.campaign_id,j.campaign,j.asset,j.error].join(' ').toLowerCase().includes(query.toLowerCase()));
  if(tab==='Upcoming')items.sort((a,b)=>Date.parse(a.due)-Date.parse(b.due));
  const filtered=(events.data||[]).filter(e=>(!status||e.severity===status)&&[e.message,e.kind,e.campaign,e.severity].join(' ').toLowerCase().includes(query.toLowerCase()));
  return <>
    <PageHead title="Schedule" description="Review upcoming posts in order of publication, inspect attempts and check delivery history." actions={<><Badge tone={overview?.worker_online?'green':'amber'}>{overview?.worker_online?'Worker online':'Worker offline'}</Badge><LinkButton icon={Download} href={API+url('/execution/export',env)}>Export logs</LinkButton></>}/>
    {env==='simulation'&&<div className="notice execution-notice"><FlaskConical size={16}/><span>Simulation controls</span><div className="push inline"><select aria-label="Simulation failure scenario" value={fault} onChange={e=>setFault(e.target.value)}><option value="transient">Transient error</option><option value="expired">Expired authorisation</option><option value="format">Unavailable format</option><option value="timeout">Timeout after acceptance</option></select><Button onClick={async()=>{try{await api('/simulation/failures','POST',{count:1,scenario:fault});invalidate();toast('The failure scenario is armed for the next simulation job.');}catch(err){toast(err.message,true);}}}>{fault==='transient'?'Inject transient failure':'Inject failure'}</Button><Button onClick={async()=>{try{const r=await api('/simulation/advance','POST');invalidate();toast(r.advanced+' publications moved into the queue.');}catch(err){toast(err.message,true);}}}>Advance schedule</Button></div></div>}
    <div className="mini-stats">{states.map(k=><button key={k} className={'panel mini-stat '+(status===k?'current':'')} onClick={()=>{setStatus(status===k?'':k);selection.clear();setPage(1);}}><span>{k}</span><strong>{tab!=='Event log'?(overview?.jobs?.[k]||0):(events.data||[]).filter(e=>e.severity===k).length}</strong></button>)}</div>
    <Tabs values={['Upcoming','All jobs','Event log']} value={tab} onChange={v=>{setTab(v);setStatus('');selection.clear();setPage(1);}}/>
    <Panel>
      <div className="toolbar"><SearchBox placeholder={tab!=='Event log'?'Search jobs…':'Search execution events…'} value={query} onChange={v=>{setQuery(v);selection.clear();setPage(1);}}/><select aria-label="Execution status filter" value={status} onChange={e=>{setStatus(e.target.value);selection.clear();setPage(1);}}><option value="">{tab!=='Event log'?'All job states':'All severities'}</option>{states.map(k=><option key={k}>{k}</option>)}</select></div>
      {tab!=='Event log'&&<BulkActions {...{env,selection,invalidate,toast}} items={items.filter(cancellable)} filtered={!!(status||query)} afterChange={()=>setPage(1)}/>}
      {tab!=='Event log'?(jobs.data?<JobRows selection={selection} jobs={items.slice((page-1)*12,page*12)} onSelect={onJob}/>:<Load error={jobs.error}/>):(events.data?<EventList events={filtered.slice((page-1)*12,page*12)} limit={12} onSelect={e=>e.job_id?onJob(e.job_id):e.campaign_id&&go('/campaigns/'+e.campaign_id+'/Activity')}/>:<Load error={events.error}/>)}
      <Pager page={page} setPage={setPage} total={tab!=='Event log'?items.length:filtered.length}/>
    </Panel>
  </>;
}

export function JobInspector({id,close,refresh,invalidate,toast}){
  const {data,error}=useData('/jobs/'+id,refresh,900);
  const [retry,setRetry]=useState(false),[checked,setChecked]=useState(false),[confirmation,setConfirmation]=useState(''),[busy,setBusy]=useState(false);
  async function action(value,payload={}){
    setBusy(true);
    try{await api('/jobs/'+id+'/'+value,'POST',payload);invalidate();setRetry(false);setChecked(false);toast(value==='retry'?'Job queued for manual retry.':value==='not-posted'?'Marked as not posted.':'Job updated.');}
    catch(err){toast(err.message,true);}finally{setBusy(false);}
  }
  return <Drawer title="Publication job" subtitle={id} onClose={close}>{!data?<Load error={error}/>:<>
    <Badge>{data.state}</Badge><Definition entries={[[ 'Campaign',<a href={'#/campaigns/'+data.campaign_id+'/Execution'} onClick={close}>{data.campaign_id}</a>],['Scheduled (IST)',date(data.due,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'})],['Attempts',data.attempt],['External ID',data.external_id]]}/>
    <div className="inline">{data.can_retry&&<Button icon={Play} disabled={busy} onClick={()=>{if(data.environment==='live'){setConfirmation('');setRetry(true);}else action('retry');}}>Retry job</Button>}{['Scheduled','Queued','Retry scheduled'].includes(data.state)&&<Button tone="danger" icon={CircleStop} disabled={busy} onClick={()=>action('cancel')}>Cancel job</Button>}{data.can_mark_not_posted&&<Button disabled={busy} onClick={()=>setChecked(true)}>It was not posted</Button>}</div>
    {data.state==='Failed'&&data.environment==='live'&&!data.publish_started&&!data.can_retry&&<p className="muted">Retry needs a running or failed campaign. Resume it if it is paused.</p>}
    {checked&&<Modal title="Confirm it was not posted" description="Open the account on Instagram first. Retrying a post that is already there publishes it twice." onClose={()=>setChecked(false)}>
      <div className="dialog-body dialog-actions"><Button type="button" onClick={()=>setChecked(false)}>Go back</Button><Button tone="danger" disabled={busy} onClick={()=>action('not-posted',{confirm:'NOT POSTED'})}>I checked, it is not there</Button></div>
    </Modal>}
    {retry&&<Modal title="Retry live publication" description="This will queue the approved post for Instagram." onClose={()=>setRetry(false)}>
      <form className="dialog-body form-grid" onSubmit={event=>{event.preventDefault();action('retry',{confirm:confirmation});}}>
        <Field label="Type PUBLISH LIVE to confirm"><input autoFocus value={confirmation} onChange={e=>setConfirmation(e.target.value)}/></Field>
        <div className="dialog-actions"><Button type="button" onClick={()=>setRetry(false)}>Cancel</Button><Button type="submit" tone="danger" disabled={confirmation!=='PUBLISH LIVE'||busy}>Retry live publication</Button></div>
      </form>
    </Modal>}
    <h3>Attempt history</h3>{data.attempts.length?data.attempts.map(a=>{
      const d=a.diagnostics;
      return <Panel key={a.number} className="attempt"><div className="inline spread"><b>Attempt {a.number}</b><Badge>{a.result||'Processing'}</Badge></div>
        <p className="mono muted">{date(a.started,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'})}</p>{a.error&&<p>{a.error}</p>}
        {d&&<Definition entries={[
          ['Stage',d.stage?.replaceAll('_',' ')],['Instagram response',d.provider?.message||d.provider?.code],
          ['File bytes',d.media?.bytes]
        ].filter(([,value])=>value!=null)}/>}
      </Panel>;
    }):<p className="muted">Job has not been attempted.</p>}
  </>}</Drawer>;
}

export function Intelligence({env,refresh}){
  const {data,error}=useData(url('/agent-runs',env),refresh,2100);
  const [selected,setSelected]=useState('');
  const chosen=selected||data?.[0]?.id;
  const run=useData(chosen?'/agent-runs/'+chosen:null,refresh,1300).data;
  const subtitle='Review campaign plans, decisions and validation results.';
  return <><PageHead title={'Agent logs'} description={subtitle} actions={<Badge dot={false} tone="blue">Stored decisions</Badge>}/>
    {!data?<Load error={error}/>:!data.length?<Panel><Empty icon={GitFork} title="No orchestration runs" text="Generate a plan from a draft campaign."/></Panel>:
    <div className="split intelligence"><Panel title="Run history" subtitle={data.length+' orchestration runs'}><div className="run-history">{data.map(r=><button className={'item-button '+(r.id===chosen?'selected':'')} key={r.id} onClick={()=>setSelected(r.id)}><span><strong>{r.campaign}</strong><small>{r.id} · v{r.version} · {relative(r.created)}</small></span><Badge>{r.status}</Badge></button>)}</div></Panel>
      <Panel title={'Planning decisions'} subtitle={run?run.id:'Loading run…'} action={run&&<button className="text-button" onClick={()=>go('/campaigns/'+run.campaign_id+'/Strategy')}>Campaign <ArrowUpRight size={14}/></button>}>
        {run&&<div className="panel-body"><PlanSummary run={run} currency={run.input?.currency||'INR'}/></div>}
        <AgentSteps run={run}/>
      </Panel></div>}
  </>;
}
export function BrandDirectory({refresh,invalidate,toast}){
  const {data,error}=useData('/brands',refresh);
  const [adding,setAdding]=useState(false),[selected,setSelected]=useState(null);
  return <><PageHead title="Brands" description="Manage brand records and campaign guidelines." actions={<Button tone="primary" icon={Plus} onClick={()=>setAdding(true)}>New brand</Button>}/>
    <Panel title="Brand directory" subtitle={(data?.length||0)+' brands'}>{!data?<Load error={error}/>:<DataTable columns={['Brand','Campaigns','Created',' ']}>{data.map(b=><tr key={b.id} className="click-row" onClick={()=>setSelected(b)}><td><button className="identity text-link" onClick={e=>{e.stopPropagation();setSelected(b);}}><BrandIcon brand={b.name}/><strong>{b.name}</strong></button></td><td className="mono">{b.campaigns}</td><td>{date(b.created)}</td><td><ArrowUpRight size={15}/></td></tr>)}</DataTable>}</Panel>
    {adding&&<Modal title="Create brand" onClose={()=>setAdding(false)}><BrandForm onClose={()=>setAdding(false)} onSave={()=>{setAdding(false);invalidate();toast('Brand added.');}}/></Modal>}
    {selected&&<Drawer title={selected.name} subtitle={selected.id} onClose={()=>setSelected(null)}><BrandIcon brand={selected.name} size={56}/><Definition entries={[[ 'Campaigns',selected.campaigns],['Created',date(selected.created)],['Brand guidelines',selected.guidelines||'No guidelines recorded']]}/></Drawer>}
  </>;
}
export function Approvals({env,refresh,invalidate,toast}){
  const {data,error}=useData(url('/approvals',env),refresh,1700);
  const [view,setView]=useRemember(env+':approvals:tab','Pending');
  const filtered=(data||[]).filter(a=>view!=='Pending'||a.status==='Pending');
  return <><PageHead title="Approvals" description="Review campaign plans before campaigns enter the publishing queue."/><Tabs values={['Pending','History']} value={view} onChange={setView}/>
    <Panel>{!data?<Load error={error}/>:filtered.length?<DataTable columns={['Campaign','Request','Requested','Status','Actions']}>{filtered.map(a=><tr key={a.id}><td><a href={'#/campaigns/'+a.campaign_id+'/Strategy'}>{a.campaign}</a></td><td className="mono">{a.id}</td><td>{date(a.created)}</td><td><Badge>{a.status}</Badge></td><td><button className="text-button" onClick={()=>go('/campaigns/'+a.campaign_id+'/Strategy')}>Review plan <ArrowRight size={15}/></button></td></tr>)}</DataTable>:<Empty icon={ShieldCheck} title="No approval requests" text="New campaign approval requests will appear here."/>}</Panel>
  </>;
}
export function Settings({tab,env,setEnv,theme,setTheme,refresh,invalidate,toast}){
  const {data,error}=useData('/simulation/status',refresh,2800);
  const ops=useData('/operations/status',refresh,10000).data;
  if(tab==='logs')return <Intelligence {...{env,refresh}}/>;
  if(tab==='brands')return <BrandDirectory {...{refresh,invalidate,toast}}/>;
  return <Preferences {...{env,setEnv,theme,setTheme,invalidate,toast,data,error,ops}}/>;
}
function Preferences({env,setEnv,theme,setTheme,invalidate,toast,data,error,ops}){
  const [reset,setReset]=useState(false),[confirmation,setConfirmation]=useState('');
  async function toggle(key,enabled){
    try{await api('/settings/'+key,'POST',{enabled});invalidate();toast('Publishing settings updated.');}catch(err){toast(err.message,true);}
  }
  return <><PageHead title="Settings" description="Configure workspace preferences and publishing controls."/>
    <Panel title="Services" action={<div className="inline"><Button onClick={()=>go('/settings/brands')}>Brands</Button><Button onClick={()=>go('/settings/logs')}>Agent logs</Button></div>}>
      {ops&&<Definition entries={[['Browserless token',ops.browserless?'Configured':'Missing'],['Claude',ops.model||'Unavailable'],['Worker',ops.worker_online?'Online':'Offline'],['Live publishing',ops.live_publishing?'Enabled':'Disabled'],['Last snapshot',ops.last_snapshot||'None'],['Unverified posts',ops.unverified]]}/>}
    </Panel>
    <div className="split"><Panel title="Workspace preferences"><div className="panel-body stack"><Definition entries={[[ 'Workspace','Relay Studio'],['Role','Workspace operator'],['Local time','Asia/Kolkata (IST)']]}/>
      <Field label="Workspace environment"><select value={env} onChange={e=>setEnv(e.target.value)}><option value="simulation">Sandbox</option><option value="live">Live Instagram</option></select></Field>
      <Field label="Appearance"><select value={theme} onChange={e=>setTheme(e.target.value)}><option value="dark">Dark</option><option value="light">Light</option></select></Field></div></Panel>
      <Panel title="Publishing control" subtitle="Applies to the publishing worker">{data?<div className="panel-body stack">
        <div className="item-button connection"><span><strong>Worker queue</strong><small>{data.paused?'Paused':'Accepting due jobs'}</small></span><Button icon={data.paused?Play:Pause} onClick={()=>toggle('worker_paused',!data.paused)}>{data.paused?'Resume worker':'Pause worker'}</Button></div>
        <div className="item-button connection"><span><strong>Emergency publishing stop</strong><small>{data.emergency?'Active across all environments':'Inactive'}</small></span><Button icon={CircleStop} tone={data.emergency?'':'danger'} onClick={()=>toggle('emergency',!data.emergency)}>{data.emergency?'Lift stop':'Stop publishing'}</Button></div>
      </div>:<Load error={error}/>}</Panel>
      {env==='simulation'&&<Panel title="Simulation controls" subtitle="Manage fictional authorisations and sample data"><div className="panel-body stack">
      <Button onClick={async()=>{try{const result=await api('/simulation/restore-authorisations','POST');invalidate();toast(result.restored+' fictional authorisations restored.');}catch(err){toast(err.message,true);}}}>Restore fictional authorisations</Button>
      <Button tone="danger" onClick={()=>{setConfirmation('');setReset(true);}}>Reset simulation</Button></div></Panel>}
    </div>
    {reset&&<Modal title="Reset simulation" description="This clears simulation campaigns and execution history, then restores the original sample workspace. Brands, uploaded assets and live campaigns are preserved." onClose={()=>setReset(false)}><form className="dialog-body form-grid" onSubmit={async e=>{e.preventDefault();try{await api('/simulation/reset','POST',{confirm:confirmation});invalidate();setReset(false);toast('Simulation restored.');}catch(err){toast(err.message,true);}}}><Field label="Type RESET SIMULATION to continue"><input value={confirmation} onChange={e=>setConfirmation(e.target.value)} autoFocus/></Field><div className="dialog-actions"><Button type="button" onClick={()=>setReset(false)}>Cancel</Button><Button type="submit" tone="danger" disabled={confirmation!=='RESET SIMULATION'}>Reset simulation</Button></div></form></Modal>}
  </>;
}
