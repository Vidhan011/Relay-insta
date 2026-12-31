import {useRemember} from './common.jsx';
import {CloudProfiles,VoiceForm} from './cloud-profiles.jsx';
import React,{useMemo,useRef,useState} from 'react';
import { ArrowUpRight, Boxes, CircleHelp, Globe, List, Maximize, Minus, Network as NetworkIcon, Plus, Users } from 'lucide-react';
import { api, Badge, BrandIcon, Button, DataTable, Definition, Drawer, Empty, Field, go, Load, Modal, money, number, PageHead, Pager, Panel, SearchBox, Tabs, url, useData } from './common.jsx';
import { MARKETS } from './campaigns.jsx';

export default function Network({env,refresh,browserTask,invalidate,toast,subroute,onAccount,onAsset,onJob}){
  const accounts=useData(url('/accounts',env),refresh), groups=useData(url('/account-groups',env),refresh).data||[], campaigns=useData(url('/campaigns',env),refresh).data||[];
  const [view,setView]=useRemember(env+':network:view','Accounts'),[query,setQuery]=useRemember(env+':network:query',''),[market,setMarket]=useState(''),[status,setStatus]=useState(subroute||''),[page,setPage]=useState(1),[selected,setSelected]=useState([]),[adding,setAdding]=useState(false),[groupFilter,setGroupFilter]=useState('');
  const data=accounts.data;
  if(!data)return <Load error={accounts.error}/>;
  const groupMembers=groups.find(g=>g.id===groupFilter)?.members;
  const filtered=data.filter(a=>(!groupMembers||groupMembers.includes(a.id))&&(!status||a.status===status)&&(!market||a.market===market)&&[a.name,a.handle,a.market,a.category,a.language].join(' ').toLowerCase().includes(query.toLowerCase()));
  function toggle(id){setSelected(prev=>prev.includes(id)?prev.filter(a=>a!==id):[...prev,id]);}
  return <>
    <PageHead title="Accounts" description={data.length+(env==='simulation'?' sandbox accounts':' Instagram accounts in Relay')}/>
    {env==='live'&&<CloudProfiles accounts={data} {...{refresh,invalidate,browserTask}}/>}
    <Tabs values={['Accounts','Account groups','Advanced topology']} value={view} onChange={setView}/>
    {view==='Accounts'&&<Panel>
      <div className="toolbar"><SearchBox value={query} onChange={v=>{setQuery(v);setPage(1);}} placeholder="Search accounts…"/>
      <select aria-label="Primary market" value={market} onChange={e=>{setMarket(e.target.value);setPage(1);}}><option value="">All markets</option>{MARKETS.map(m=><option key={m}>{m}</option>)}</select>
      <select aria-label="Account group" value={groupFilter} onChange={e=>{setGroupFilter(e.target.value);setPage(1);}}><option value="">All groups</option>{groups.map(g=><option key={g.id} value={g.id}>{g.name}</option>)}</select>
      <select aria-label="Account status" value={status} onChange={e=>{setStatus(e.target.value);setPage(1);}}><option value="">All connection states</option>{['Ready','Review','Expired','Disconnected'].map(s=><option key={s}>{s}</option>)}</select>
      {selected.length>0&&<Button icon={Plus} onClick={()=>setAdding(true)}>Group {selected.length} accounts</Button>}</div>
      <AccountsTable items={filtered.slice((page-1)*12,page*12)} selected={selected} toggle={toggle} onAccount={onAccount}/>
      <Pager page={page} setPage={setPage} total={filtered.length}/>
    </Panel>}
    {view==='Advanced topology'&&<Topology data={data} env={env} campaigns={campaigns} refresh={refresh} onAccount={onAccount} onAsset={onAsset} onJob={onJob}/>}
    {view==='Account groups'&&<Panel title="Account groups" subtitle="Organise accounts by market, category or campaign fit">{groups.length?<DataTable columns={['Group','Members','']} >{groups.map(g=><tr key={g.id} className="click-row" onClick={()=>{setQuery('');setGroupFilter(g.id);setMarket('');setStatus('');setPage(1);setView('Accounts');}}><td><div className="identity"><span className="event-icon"><Boxes size={16}/></span><strong>{g.name}</strong></div></td><td className="mono">{g.count}</td><td><ArrowUpRight size={15}/></td></tr>)}</DataTable>:<Empty icon={Users} title="No account groups" text="Select accounts to create a group."/>}</Panel>}
    {adding&&<Modal title="Create account group" description={selected.length+' selected accounts'} onClose={()=>setAdding(false)}><form className="dialog-body form-grid" onSubmit={async e=>{e.preventDefault();try{await api(url('/account-groups',env),'POST',{name:new FormData(e.currentTarget).get('name'),account_ids:selected});setAdding(false);setSelected([]);setView('Account groups');invalidate();toast('Account group created.');}catch(err){toast(err.message,true);}}}><Field label="Group name"><input name="name" required autoFocus maxLength={100}/></Field><div className="dialog-actions"><Button type="button" onClick={()=>setAdding(false)}>Cancel</Button><Button type="submit" tone="primary">Create group</Button></div></form></Modal>}
  </>;
}
function AccountsTable({items,selected,toggle,onAccount}){
  if(!items.length)return <Empty icon={Users} title="No matching accounts" text="Adjust filters or sync and verify a Browserless profile in Live."/>;
  return <DataTable columns={[' ','Account','Type','Category','Market','Followers','Observed reach','Connection']}>{items.map(a=><tr key={a.id} className="click-row" onClick={()=>onAccount(a.id)}>
    <td><input aria-label={'Select '+a.name} type="checkbox" checked={selected.includes(a.id)} onClick={e=>e.stopPropagation()} onChange={()=>toggle(a.id)}/></td>
    <td><button className="identity text-link" onClick={e=>{e.stopPropagation();onAccount(a.id);}}><BrandIcon brand={a.name}/><span><strong>{a.name}</strong><small>@{a.handle}</small></span></button></td>
    <td>{a.kind}</td><td>{a.category}</td><td>{a.market}<small>{a.language}</small></td><td className="mono">{number(a.followers)}</td><td className="mono">{a.environment==='simulation'?number(a.reach):'—'}</td><td><Badge>{a.status}</Badge></td>
  </tr>)}</DataTable>;
}

export function AccountInspector({id,close,toast,refresh,invalidate,browserTask}){
  const {data,error}=useData('/accounts/'+id,refresh);
  async function action(name){
    try{await api('/accounts/'+id+'/'+name,'POST');invalidate();toast('Account updated.');}catch(err){toast(err.message,true);}
  }
  return <Drawer title={data?.name||'Account'} subtitle={data?'@'+data.handle:''} onClose={close}>
    {!data?<Load error={error}/>:<>
      <div className="profile-banner"><BrandIcon brand={data.name} size={58}/><div><strong>{data.name}</strong><p>@{data.handle}</p></div><Badge>{data.status}</Badge></div>
      <Definition entries={[[ 'Platform',data.platform],['Account type',data.kind],['Environment',data.environment],['Market',data.market],['Language',data.language],['Category',data.category],['Followers',number(data.followers)],['Observed reach',data.environment==='simulation'?number(data.reach):'Unavailable'],['Creator fee (INR)',data.environment==='simulation'?money(data.fee):'Manual terms'],['Supported formats',data.environment==='simulation'?'Image and video':'JPEG photo or MP4 reel'],['Browserless profile',data.environment==='simulation'?'Simulation':data.cloud_name||'No verified profile']]}/>
      <h3>Campaign participation</h3>
      <div className="stack">{data.assignments.map(c=><button className="item-button" key={c.id} onClick={()=>{close();go('/campaigns/'+c.id);}}><span>{c.name}</span><Badge>{c.state}</Badge></button>)}{!data.assignments.length&&<p className="muted">No campaigns linked.</p>}</div>
      {data.environment==='live'&&<>
        {data.refresh_error&&<p className="notice warning">{data.refresh_error}</p>}
        {data.cloud_id&&data.refreshed&&<p>Last verified {new Date(data.refreshed).toLocaleString()}</p>}
        <div className="inline">
          {data.cloud_id&&<Button disabled={!!browserTask} onClick={async()=>{try{await api('/browserless/verify','POST',{id:data.cloud_id},'Verifying @'+data.handle);toast('@'+data.handle+' verified.');}catch(e){toast(e.message);}finally{invalidate();}}}>Verify session</Button>}
          {data.status!=='Disconnected'&&<Button tone="danger" disabled={!!browserTask} onClick={()=>{if(window.confirm('Disconnect from Relay? Your Browserless profile will stay saved.'))return action('disconnect');}}>Disconnect</Button>}
        </div>
        {data.status==='Ready'&&<VoiceForm account={data} invalidate={invalidate} toast={toast}/>}
      </>}
    </>}
  </Drawer>;
}

function Topology({data,campaigns,refresh,onAccount,onAsset,onJob}){
  const [campaignId,setCampaign]=useState(''),[grouping,setGrouping]=useState('market'),[q,setQuery]=useState(''),[status,setStatus]=useState(''),[group,setGroup]=useState(null),[matrix,setMatrix]=useState({s:1,x:0,y:0});
  const drag=useRef(null);
  const {data:cp}=useData(campaignId?'/campaigns/'+campaignId:null,refresh,2500);
  const selectedCp=cp?.id===campaignId?cp:null;
  const matches=useMemo(()=>{
    const ids=selectedCp?new Set(selectedCp.account_ids):null;
    return data.filter(a=>(!ids||ids.has(a.id))&&(!status||a.status===status)&&[a.name,a.handle,a[grouping]].join(' ').toLowerCase().includes(q.toLowerCase()));
  },[data,selectedCp,grouping,q,status]);
  const groups=Object.entries(matches.reduce((out,a)=>{const k=a[grouping];(out[k]||=[]).push(a);return out;},{})).sort(([a],[b])=>a.localeCompare(b));
  const selected=groups.find(([name])=>name===group);
  const nodes=selected?.[1]||[];
  const matchById=new Map(selectedCp?.assignments.map(a=>[a.account_id,a])||[]);
  const jobsByAssignment=new Map(selectedCp?.jobs.map(j=>[j.assignment_id,j])||[]);
  const isCampaign=!!selectedCp;
  const zoom=delta=>setMatrix(prev=>({...prev,s:Math.max(.5,Math.min(1.5,prev.s+delta))}));
  return <Panel className="topology-panel" title="Network topology" subtitle="Select a segment to inspect its accounts and campaign relationships.">
    <div className="toolbar"><SearchBox value={q} onChange={setQuery} placeholder="Search network nodes…"/>
      <select aria-label="Topology campaign" value={campaignId} onChange={e=>{setCampaign(e.target.value);setGroup(null);}}><option value="">Entire network</option>{campaigns.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select>
      <select aria-label="Group network by" value={grouping} onChange={e=>{setGrouping(e.target.value);setGroup(null);}}><option value="market">By geography</option><option value="category">By category</option><option value="status">By status</option></select>
      <select aria-label="Filter topology status" value={status} onChange={e=>setStatus(e.target.value)}><option value="">All connection states</option>{['Ready','Review','Expired','Disconnected'].map(s=><option key={s}>{s}</option>)}</select>
    </div>
    <div className="topology" onPointerDown={e=>{if(e.target.closest('button,a,.graph-node'))return;drag.current={px:e.clientX,py:e.clientY,x:matrix.x,y:matrix.y};e.currentTarget.setPointerCapture(e.pointerId);}} onPointerMove={e=>{if(drag.current)setMatrix(prev=>({...prev,x:drag.current.x+e.clientX-drag.current.px,y:drag.current.y+e.clientY-drag.current.py}));}} onPointerUp={()=>{drag.current=null;}} onPointerCancel={()=>{drag.current=null;}}>
      <div className="graph-controls"><Button aria-label="Zoom out" onClick={()=>zoom(-.15)} icon={Minus}/><Button aria-label="Zoom in" onClick={()=>zoom(.15)} icon={Plus}/><Button aria-label="Fit graph" onClick={()=>setMatrix({s:1,x:0,y:0})} icon={Maximize}/></div>
      <div className="graph" style={{transform:`translate(${matrix.x}px,${matrix.y}px) scale(${matrix.s})`}}>
        <div className="graph-row root"><button className="graph-node" onClick={()=>isCampaign&&go('/campaigns/'+selectedCp.id)}><NetworkIcon size={20}/><span><strong>{selectedCp?.name||'Distribution network'}</strong><small>{matches.length} accounts {isCampaign?'· '+selectedCp.state:''}</small></span></button></div>
        {groups.length>0?<><div className="graph-stem"/><div className="graph-row branches">{groups.map(([name,list])=><button type="button" onClick={()=>setGroup(name===group?null:name)} className={'graph-node '+(group===name?'active':'')} key={name}><Globe size={14}/><span><strong>{name}</strong><small>{list.length} accounts</small></span></button>)}</div></>:<Empty title="No matching nodes"/>}
        {group&&nodes.length>0&&<><div className="graph-stem"/><div className="graph-row leaves">{nodes.map(account=>{
          const assignment=matchById.get(account.id), job=assignment?jobsByAssignment.get(assignment.id):null;
          return <div className="graph-node account-node" key={account.id}><button type="button" onClick={()=>onAccount(account.id)}><strong>{account.name}</strong><small>@{account.handle}</small></button>
            {assignment&&<button type="button" className="node-link" onClick={()=>onAsset(assignment.asset_id)}>{assignment.asset}</button>}
            {job&&<button type="button" className="node-link" onClick={()=>onJob(job.id)}>{job.state}</button>}
          </div>;
        })}</div></>}
      </div>
    </div>
  </Panel>;
}
