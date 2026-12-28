import RemoteBrowser, {Browserless} from './remote-browser.jsx';
import React,{useEffect,useState} from 'react';
import { Activity, ArrowRight, ArrowUpRight, AudioLines, Boxes, CircleStop, Download, FlaskConical, GitFork, Globe, Instagram, Pause, Play, Plus, Radio, ShieldCheck, TriangleAlert, Zap } from 'lucide-react';
import { API, api, Badge, BrandIcon, Button, compact, DataTable, date, Definition, Drawer, Empty, Field, go, LinkButton, Load, Modal, money, number, PageHead, Pager, Panel, relative, SearchBox, Tabs, url, useData } from './common.jsx';
import { AgentSteps, BrandForm, JobRows, PlanSummary } from './campaigns.jsx';
import { Chart, EventList, StatGrid } from './overview.jsx';

export function Analytics({env,refresh}){
  const [days,setDays]=useState(30),[campaign,setCampaign]=useState('');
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
  const jobs=useData(url('/jobs',env),refresh,1400),events=useData(url('/execution/events',env),refresh,1400), overview=useData(url('/analytics/overview',env),refresh,2100).data;
  const [query,setQuery]=useState(''),[status,setStatus]=useState(''),[page,setPage]=useState(1),[tab,setTab]=useState('Jobs'),[fault,setFault]=useState('transient');
  const items=(jobs.data||[]).filter(j=>(!status||j.state===status)&&[j.handle,j.id,j.campaign,j.asset,j.error].join(' ').toLowerCase().includes(query.toLowerCase()));
  const filtered=(events.data||[]).filter(e=>(!status||e.severity===status)&&[e.message,e.kind,e.campaign,e.severity].join(' ').toLowerCase().includes(query.toLowerCase()));
  return <>
    <PageHead title="Execution monitor" description="Inspect job status, provider responses and publishing attempts." actions={<><Badge tone={overview?.worker_online?'green':'amber'}>{overview?.worker_online?'Worker online':'Worker offline'}</Badge><LinkButton icon={Download} href={API+url('/execution/export',env)}>Export logs</LinkButton></>}/>
    {env==='simulation'&&<div className="notice execution-notice"><FlaskConical size={16}/><span>Simulation controls</span><div className="push inline"><select aria-label="Simulation failure scenario" value={fault} onChange={e=>setFault(e.target.value)}><option value="transient">Transient error</option><option value="expired">Expired authorisation</option><option value="format">Unavailable format</option><option value="timeout">Timeout after acceptance</option></select><Button onClick={async()=>{try{await api('/simulation/failures','POST',{count:1,scenario:fault});invalidate();toast('The failure scenario is armed for the next simulation job.');}catch(err){toast(err.message,true);}}}>{fault==='transient'?'Inject transient failure':'Inject failure'}</Button><Button onClick={async()=>{try{const r=await api('/simulation/advance','POST');invalidate();toast(r.advanced+' publications moved into the queue.');}catch(err){toast(err.message,true);}}}>Advance schedule</Button></div></div>}
    <div className="mini-stats">{(tab==='Jobs'?['Scheduled','Queued','Retry scheduled','Verified','Failed','Blocked']:['info','success','warning']).map(k=><button key={k} className={'panel mini-stat '+(status===k?'current':'')} onClick={()=>{setStatus(status===k?'':k);setPage(1);}}><span>{k}</span><strong>{tab==='Jobs'?(overview?.jobs?.[k]||0):(events.data||[]).filter(e=>e.severity===k).length}</strong></button>)}</div>
    <Tabs values={['Jobs','Event log']} value={tab} onChange={v=>{setTab(v);setStatus('');setPage(1);}}/>
    <Panel>
      <div className="toolbar"><SearchBox placeholder={tab==='Jobs'?'Search jobs…':'Search execution events…'} value={query} onChange={v=>{setQuery(v);setPage(1);}}/><select aria-label="Execution status filter" value={status} onChange={e=>{setStatus(e.target.value);setPage(1);}}><option value="">{tab==='Jobs'?'All job states':'All severities'}</option>{(tab==='Jobs'?['Scheduled','Queued','Processing','Verified','Retry scheduled','Failed','Blocked','Cancelled','Unknown outcome']:['info','success','warning']).map(k=><option key={k}>{k}</option>)}</select></div>
      {tab==='Jobs'?(jobs.data?<JobRows jobs={items.slice((page-1)*12,page*12)} onSelect={onJob}/>:<Load error={jobs.error}/>):(events.data?<EventList events={filtered.slice((page-1)*12,page*12)} limit={12} onSelect={e=>e.job_id?onJob(e.job_id):e.campaign_id&&go('/campaigns/'+e.campaign_id+'/Activity')}/>:<Load error={events.error}/>)}
      <Pager page={page} setPage={setPage} total={tab==='Jobs'?items.length:filtered.length}/>
    </Panel>
  </>;
}

export function JobInspector({id,close,refresh,invalidate,toast}){
  const {data,error}=useData('/jobs/'+id,refresh,900);
  const [retry,setRetry]=useState(false),[confirmation,setConfirmation]=useState(''),[busy,setBusy]=useState(false);
  async function action(value,payload={}){
    setBusy(true);
    try{await api('/jobs/'+id+'/'+value,'POST',payload);invalidate();setRetry(false);toast(value==='retry'?'Job queued for manual retry.':'Job updated.');}
    catch(err){toast(err.message,true);}finally{setBusy(false);}
  }
  return <Drawer title="Publication job" subtitle={id} onClose={close}>{!data?<Load error={error}/>:<>
    <Badge>{data.state}</Badge><Definition entries={[[ 'Campaign',<a href={'#/campaigns/'+data.campaign_id+'/Execution'} onClick={close}>{data.campaign_id}</a>],['Scheduled (IST)',date(data.due,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'})],['Attempts',data.attempt],['External ID',data.external_id]]}/>
    <div className="inline">{data.can_retry&&<Button icon={Play} disabled={busy} onClick={()=>{if(data.environment==='live'){setConfirmation('');setRetry(true);}else action('retry');}}>Retry job</Button>}{['Scheduled','Queued','Retry scheduled'].includes(data.state)&&<Button tone="danger" icon={CircleStop} disabled={busy} onClick={()=>action('cancel')}>Cancel job</Button>}</div>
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

export function Intelligence({env,refresh,mode}){
  const {data,error}=useData(url('/agent-runs',env),refresh,2100);
  const [selected,setSelected]=useState('');
  const chosen=selected||data?.[0]?.id;
  const run=useData(chosen?'/agent-runs/'+chosen:null,refresh,1300).data;
  const subtitle=mode==='agents'?'Inspect specialist outputs and validation results.':'Review orchestration runs and the decisions behind each campaign plan.';
  return <><PageHead title={mode==='agents'?'Agent activity':'Orchestrator'} description={subtitle} actions={<Badge dot={false} tone="blue">Stored decisions</Badge>}/>
    {!data?<Load error={error}/>:!data.length?<Panel><Empty icon={GitFork} title="No orchestration runs" text="Generate a plan from a draft campaign."/></Panel>:
    <div className="split intelligence"><Panel title="Run history" subtitle={data.length+' orchestration runs'}><div className="run-history">{data.map(r=><button className={'item-button '+(r.id===chosen?'selected':'')} key={r.id} onClick={()=>setSelected(r.id)}><span><strong>{r.campaign}</strong><small>{r.id} · v{r.version} · {relative(r.created)}</small></span><Badge>{r.status}</Badge></button>)}</div></Panel>
      <Panel title={mode==='agents'?'Specialist decisions':'Workflow decisions'} subtitle={run?run.id:'Loading run…'} action={run&&<button className="text-button" onClick={()=>go('/campaigns/'+run.campaign_id+'/Strategy')}>Campaign <ArrowUpRight size={14}/></button>}>
        {run&&mode!=='agents'&&<div className="panel-body"><PlanSummary run={run} currency={run.input?.currency||'INR'}/></div>}
        <AgentSteps run={run}/>
      </Panel></div>}
  </>;
}
export function Audience({env,refresh,onAccount}){
  const {data,error}=useData(url('/accounts',env),refresh);
  const [sel,setSel]=useState('');
  if(!data)return <Load error={error}/>;
  const markets={};
  for(const a of data)(markets[a.market]||=[]).push(a);
  const sorted=Object.entries(markets).sort((a,b)=>b[1].length-a[1].length||a[0].localeCompare(b[0]));
  const selected=sel||sorted[0]?.[0];
  const list=markets[selected]||[];
  return <><PageHead title="Audience intelligence" description="Inspect observed creator markets and language coverage."/>
    <div className="notice section-gap"><Globe size={17}/> {env==='simulation'?'This workspace uses fictional creator profiles.':''} Market affinity guides organic creator selection. Geographic coverage remains an estimate.</div>
    <div className="split">
      <Panel title="Primary markets" subtitle="Accounts by declared market"><div className="panel-body rank-list">{sorted.map(([k,v])=><button key={k} onClick={()=>setSel(k)} className={selected===k?'selected':''}><span>{k}</span><div><i style={{width:100*v.length/(sorted[0]?.[1].length||1)+'%'}}/></div><b>{v.length}</b></button>)}{!sorted.length&&<Empty title="No markets available"/>}</div></Panel>
      <Panel title={selected||'Creator coverage'} subtitle={list.length+' accounts'}>{list.length?<DataTable columns={['Creator','Language','Followers']}>{[...list].sort((a,b)=>b.followers-a.followers).map(a=><tr key={a.id}><td><button className="text-link" onClick={()=>onAccount(a.id)}>{a.name}</button></td><td>{a.language}</td><td className="mono">{number(a.followers)}</td></tr>)}</DataTable>:<Empty title="No creator profiles"/>}</Panel>
    </div>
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
  const [view,setView]=useState('Pending');
  const filtered=(data||[]).filter(a=>view!=='Pending'||a.status==='Pending');
  return <><PageHead title="Approvals" description="Review campaign plans before campaigns enter the publishing queue."/><Tabs values={['Pending','History']} value={view} onChange={setView}/>
    <Panel>{!data?<Load error={error}/>:filtered.length?<DataTable columns={['Campaign','Request','Requested','Status','Actions']}>{filtered.map(a=><tr key={a.id}><td><a href={'#/campaigns/'+a.campaign_id+'/Strategy'}>{a.campaign}</a></td><td className="mono">{a.id}</td><td>{date(a.created)}</td><td><Badge>{a.status}</Badge></td><td><button className="text-button" onClick={()=>go('/campaigns/'+a.campaign_id+'/Strategy')}>Review plan <ArrowRight size={15}/></button></td></tr>)}</DataTable>:<Empty icon={ShieldCheck} title="No approval requests" text="New campaign approval requests will appear here."/>}</Panel>
  </>;
}
export function Memory({env,refresh}){
  const brands=useData('/brands',refresh).data||[];
  const runs=useData(url('/agent-runs',env),refresh).data||[];
  return <><PageHead title="Knowledge & memory" description="Browse approved brand guidance and historical planning decisions."/>
    <div className="split"><Panel title="Brand guidelines">{brands.map(b=><details className="knowledge-item" key={b.id}><summary>{b.name}</summary><p>{b.guidelines||'No guidelines stored.'}</p></details>)}</Panel>
      <Panel title="Campaign plan history">{runs.length?<div className="run-history">{runs.map(r=><button className="item-button" key={r.id} onClick={()=>go('/campaigns/'+r.campaign_id+'/Strategy')}><span><strong>{r.campaign}</strong><small>Version {r.version} · {date(r.created)}</small></span><Badge>{r.status}</Badge></button>)}</div>:<Empty icon={Boxes} title="No historical plans"/>}</Panel></div>
  </>;
}
function ConnectBrowser({toast,onDone}){
  const [token,setToken]=useState(null),[state,setState]=useState(null);
  useEffect(()=>{
    if(!token)return;
    let alive=true;
    const tick=async()=>{
      try{const r=await api('/integrations/instagram/browser/'+token);if(!alive)return;setState(r);
        if(r.state==='connected'){toast('@'+r.handle+' connected through the browser.');setToken(null);onDone&&onDone();}
        else if(r.state==='failed'||r.state==='cancelled'){toast(r.error||'Browser sign-in stopped.',true);setToken(null);}
      }catch(err){if(alive){toast(err.message,true);setToken(null);}}
    };
    const id=setInterval(tick,2000);tick();
    return()=>{alive=false;clearInterval(id);};
  },[token]);
  async function start(){
    try{const r=await api('/integrations/instagram/browser','POST',{});setState({state:'waiting'});setToken(r.token);}catch(err){toast(err.message,true);}
  }
  return <div className="stack">
    <p className="muted">Recommended. RELAY opens a Chromium window on the computer running RELAY. Sign in there yourself, including any two-factor code or security check. RELAY keeps that browser profile for the account and never sees your password.</p>
    {token?<div className="notice">{state?.signed_in?'Signed in. Confirming which account it is… The window closes by itself when RELAY is done.':'Waiting for you to finish signing in to Instagram in the Chromium window. Leave it open afterwards; RELAY closes it when the account is saved.'}</div>
      :<Button onClick={start}>Sign in with browser</Button>}
  </div>;
}
function ConnectPassword({toast,onDone}){
  const [username,setUsername]=useState(''),[password,setPassword]=useState(''),[twoFA,setTwoFA]=useState(''),[busy,setBusy]=useState(false);
  return <form className="form-grid" onSubmit={async e=>{e.preventDefault();setBusy(true);try{const r=await api('/integrations/instagram/password','POST',{username,password,verification_code:twoFA});setUsername('');setPassword('');setTwoFA('');toast('@'+r.account.handle+' connected.');onDone&&onDone();}catch(err){toast(err.message,true);}finally{setBusy(false);}}}>
    <Field label="Instagram username" help="The account you want RELAY to post and comment from."><input autoComplete="off" autoCapitalize="none" spellCheck={false} value={username} onChange={e=>setUsername(e.target.value)} placeholder="account"/></Field>
    <Field label="Instagram password" help="Encrypted at rest; never returned by the API. Leave the field filled if you already logged in on this device."><input type="password" autoComplete="off" spellCheck={false} value={password} onChange={e=>setPassword(e.target.value)} placeholder="••••••••••"/></Field>
    <Field label="Two-factor code (if asked)" help="Leave blank unless Instagram asks for a 6-digit authenticator or SMS code."><input inputMode="numeric" autoComplete="one-time-code" spellCheck={false} value={twoFA} onChange={e=>setTwoFA(e.target.value.replace(/\D/g,'').slice(0,8))} placeholder="123456"/></Field>
    <Button type="submit" disabled={busy||!username.trim()||!password}>Connect account</Button>
  </form>;
}

export function Integrations({refresh,invalidate,toast}){
  const {data,error}=useData('/integrations',refresh,5000);
  const ig=data?.instagram;
  const {data:ops}=useData('/operations/status',refresh,30000);
  return <><PageHead title="Integrations" description="Manage authorised platform connections and planning providers."/>
    {!ig?<Load error={error}/>:<div className="split">
      <Panel title="Instagram" subtitle={ig.oauth?'Meta business login':'Signed-in browser, or the private API via instagrapi'} action={<span className="event-icon"><Instagram size={18}/></span>}><div className="panel-body stack">
        <Definition entries={[['Encryption key',ig.configured?'Configured':'Configuration required'],['Live publishing',ig.live_enabled?'Enabled':'Disabled'],['Connected accounts',ig.connections.length],['Pilot format','JPEG feed image']]}/>
        {ig.oauth?(ig.configured?<><a className="button primary" href="/api/v1/integrations/instagram/authorize">Connect with Meta</a><p className="muted">Choose the professional Instagram accounts to share. Reconnecting restores access to their campaign history. Only approved JPEG feed posts are supported through Meta.</p></>:<p>Meta login is awaiting app configuration.</p>):ig.configured?<>{!ig.browserless&&<ConnectBrowser toast={toast} onDone={()=>invalidate()}/>}<details className="knowledge-item"><summary>Use username and password instead (instagrapi)</summary><ConnectPassword toast={toast} onDone={()=>invalidate()}/></details></>:<div className="notice">Set META_TOKEN_KEY (a Fernet key) in the server’s local .env file, then restart RELAY.</div>}
        {!ig.oauth&&ig.connections.length>0&&<p className="muted">Browser accounts act through their saved browser session: Claude carries out each approved comment, reply or post on screen, and RELAY checks the result on Instagram. Password accounts use instagrapi. Automating Instagram is against its Terms of Service; keep volume low.</p>}
        {ig.connections.map(c=><div className="item-button connection" key={c.id}><span><strong>@{c.handle}</strong>
          <small>{(c.login_method==='browser'?'Browser sign-in':c.login_method==='instagram'?'Password (instagrapi)':ig.oauth?'Meta business login':'Old Meta login')+(c.voice_profile?' · voice profile @'+c.voice_profile:'')}</small>
          {c.refresh_error&&<small className="error-text">{c.refresh_error}</small>}</span>
          <span className="inline"><Button onClick={async()=>{try{const r=await api('/integrations/instagram/test','POST',{account_id:c.id});toast('Connection verified for @'+r.username+'.');}catch(err){toast(err.message,true);}}}>Test connection</Button></span></div>)}</div>
      </Panel>
      {ig.browserless?<Browserless refresh={invalidate}/>:ig.embedded&&<RemoteBrowser refresh={invalidate}/>}
      {ig.oauth&&ops&&<Panel title="Cloud operations"><Definition entries={[[ 'Worker', ops.worker_online?'Online':'Heartbeat overdue'],['Last heartbeat',ops.heartbeat||'Waiting'],['Latest database snapshot',ops.last_snapshot||'Pending'],['Unverified posts',ops.unverified]]}/></Panel>}
      <Panel title="Claude" subtitle="Content Studio drafts and plan advice" action={<span className="event-icon"><Zap size={18}/></span>}><div className="panel-body stack"><Definition entries={[[ 'Planner','Deterministic'],['Model',data.model||'Not configured (set ANTHROPIC_API_KEY)'],['Instagram actions','Browser accounts: computer use, verified after'],['Approval authority','Workspace operator']]}/><p className="muted">Claude drafts narrative arcs and posts in Content Studio, adds advice to saved plans, and carries out approved comments, replies and posts for browser-connected accounts. The deterministic planner runs without it, and every draft needs a person's approval before it can publish.</p></div></Panel>
    </div>}
  </>;
}
export function Settings({env,setEnv,theme,setTheme,refresh,invalidate,toast}){
  const {data,error}=useData('/simulation/status',refresh,2800);
  const [reset,setReset]=useState(false),[confirmation,setConfirmation]=useState('');
  async function toggle(key,enabled){
    try{await api('/settings/'+key,'POST',{enabled});invalidate();toast('Publishing settings updated.');}catch(err){toast(err.message,true);}
  }
  return <><PageHead title="Settings" description="Configure workspace preferences and publishing controls."/>
    <div className="split"><Panel title="Workspace preferences"><div className="panel-body stack"><Definition entries={[[ 'Workspace','Relay Studio'],['Role','Workspace operator'],['Local time','Asia/Kolkata (IST)']]}/>
      <Field label="Reporting environment"><select value={env} onChange={e=>setEnv(e.target.value)}><option value="simulation">Simulation</option><option value="live">Live Instagram</option></select></Field>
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
