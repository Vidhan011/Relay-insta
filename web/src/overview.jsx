import React, { useId, useState } from 'react';
import { ArrowUpRight, ArrowRight, CalendarDays, CheckCheck, ChevronDown, CircleDollarSign, Eye, Layers3, Network, Radio, Plus, ShieldCheck, TriangleAlert, Workflow, Zap } from 'lucide-react';
import { Badge, BrandIcon, Button, compact, DataTable, date, Empty, go, Load, money, number, PageHead, Panel, relative, url, useData } from './common.jsx';

export function CampaignTable({items,overview=false}) {
  if(!items.length)return <Empty title="No campaigns found" text="Create a campaign or adjust your filters." />;
  return <DataTable className={overview?'overview-table':''} columns={['Campaign','Status','Accounts','Publications',...(overview?[]:['Budget']),'Spend',' ']}>
    {items.map(c=><tr key={c.id} onClick={()=>go('/campaigns/'+c.id)} className="click-row">
      <td><a href={'#/campaigns/'+c.id} className="identity"><BrandIcon brand={c.brand}/><span><strong>{c.name}</strong><small>{c.brand} <i>·</i> <span className="mono">{c.id}</span></small></span></a></td>
      <td><Badge>{c.state}</Badge></td><td className="mono">{number(c.account_count)}</td>
      <td><div className="table-progress"><span className="mono">{c.published}<span className="muted"> / {c.jobs}</span></span><div><i style={{width:(c.jobs?c.published/c.jobs*100:0)+'%'}}/></div></div></td>
      {!overview&&<td className="mono">{money(c.budget,c.currency,true)}</td>}<td className="mono">{money(c.spend,c.currency,true)}</td><td><ArrowUpRight size={15} className="muted"/></td>
    </tr>)}
  </DataTable>;
}

const eventsIcon={publish:CheckCheck,approval:ShieldCheck,plan:Workflow,schedule:CalendarDays,system:Zap,seed:Network,job:TriangleAlert};
export function EventList({events,limit=6,onSelect}){
  if(!events.length)return <Empty title="No execution events" text="New events will appear as jobs run." />;
  return <div className="event-list">{events.slice(0,limit).map(e=>{
    const Icon=eventsIcon[e.kind]||Radio;
    return <button type="button" className="event" key={e.id} onClick={()=>onSelect ? onSelect(e) : go(e.campaign_id?'/campaigns/'+e.campaign_id+'/Activity':'/execution')}>
      <span className={'event-icon '+e.severity}><Icon size={15}/></span><span className="event-copy"><strong>{e.message}</strong><small>{e.campaign||'Workspace'}</small></span><time>{relative(e.created)}</time>
    </button>;
  })}</div>;
}
function chartValues(data,metric) {
  const marks=new Map(data.series.filter(r=>r.name===metric).map(r=>[r.day,r.value]));
  const today=new Date(Date.now()+5.5*60*60*1000);
  return Array.from({length:data.days},(_,i)=>{
    const start=new Date(today); start.setUTCDate(start.getUTCDate()-data.days+i+1);
    const day=start.toISOString().slice(0,10);
    return { day, value:marks.get(day)||0 };
  });
}
export function Chart({data}){
  const [metric,setMetric]=useState(data.environment==='simulation'?'impressions':'views'),[hover,setHover]=useState(-1);
  const gradient=useId();
  const vals=chartValues(data,metric);
  const numeric=vals.map(v=>v.value);
  const maxRaw=Math.max(1,...numeric);
  const unit=10**Math.floor(Math.log10(maxRaw/4));
  const step=([1,2,2.5,5,10].find(v=>v>=maxRaw/4/unit)||10)*unit;
  const high=step*4;
  const W=740,H=217,L=46,R=14,T=14,B=181;
  const x=i=>L+i*(W-L-R)/Math.max(1,numeric.length-1);
  const y=value=>B-(value/high)*(B-T);
  const joints=numeric.map((v,i)=>[x(i),y(v)]);
  const line=joints.map(([px,py],i)=>{
    if(!i)return 'M'+px+','+py;
    const [qx,qy]=joints[i-1], mid=(qx+px)/2;
    return 'C'+mid+','+qy+' '+mid+','+py+' '+px+','+py;
  }).join(' ');
  const marks=Array.from(new Set(Array.from({length:Math.min(6,vals.length)},(_,i)=>Math.round(i*(vals.length-1)/Math.max(1,Math.min(6,vals.length)-1)))));
  const hasData=Object.hasOwn(data.metrics,metric);
  return <Panel title="Campaign performance" subtitle="Daily results across publications" className="chart-panel"
    action={<label className="select-wrap"><select aria-label="Performance metric" value={metric} onChange={e=>{setMetric(e.target.value);setHover(-1);}}>{(data.environment==='simulation'?['impressions','reach','engagements']:['views','reach','total_interactions']).map(k=><option key={k} value={k}>{k.replace('_',' ').replace(/^./,l=>l.toUpperCase())}</option>)}</select><ChevronDown size={13}/></label>}>
    <div className="chart-summary"><b>{hasData?compact(data.metrics[metric]):'—'}</b><span><i/> {data.environment==='simulation'?'Simulated':'Platform-reported'} {metric.replace('_',' ')}</span></div>
    <div className="chart-wrap" onMouseLeave={()=>setHover(-1)}>
      <svg role="img" aria-label={hasData?'Daily '+metric:'Metric unavailable'} viewBox={`0 0 ${W} ${H}`}>
        <defs><linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1"><stop className="chart-fill-high" offset="0%"/><stop className="chart-fill-low" offset="100%"/></linearGradient></defs>
        {[0,1,2,3,4].map(k=><g key={k}><line className="grid-line" x1={L} x2={W-R} y1={y(high*k/4)} y2={y(high*k/4)}/><text x={L-12} y={y(high*k/4)+4} textAnchor="end">{k?compact(high*k/4):'0'}</text></g>)}
        {marks.map(idx=><text key={idx} x={x(idx)} y={H-13} textAnchor={idx===vals.length-1?'end':idx===0?'start':'middle'}>{date(vals[idx].day,{month:'short',day:'numeric'})}</text>)}
        {hasData&&<><path d={line+` L ${x(numeric.length-1)} ${B} L ${L} ${B} Z`} fill={`url(#${gradient})`}/><path d={line} className="chart-stroke" vectorEffect="non-scaling-stroke"/></>}
        {hasData&&hover>=0&&joints[hover]&&<g><line className="chart-cursor" x1={x(hover)} x2={x(hover)} y1={T} y2={B}/><circle className="chart-point" cx={x(hover)} cy={y(numeric[hover])} r="4.5"/></g>}
        {hasData&&joints.map(([cx],i)=><rect key={i} x={cx-11} y={T} width={Math.max(22,(W-L-R)/numeric.length)} height={B-T} fill="transparent" onMouseEnter={()=>setHover(i)}/>)}
      </svg>
      {!hasData&&<div className="chart-empty">No recorded {metric.replaceAll('_',' ')} in this period</div>}
      {hasData&&hover>=0&&vals[hover]&&<div className="chart-tooltip" style={{left:Math.min(80,Math.max(7,x(hover)/W*100))+'%'}}>{date(vals[hover].day)} <strong>{number(vals[hover].value)}</strong></div>}
    </div>
  </Panel>;
}
export function StatGrid({data}){
  const net=Object.values(data.network).reduce((a,b)=>a+b,0);
  const stats=[
    ['Connected accounts',number(net),Network,number(data.network.Ready||0)+' ready to publish','/network'],
    ['Active campaigns',number(data.active),Radio,number(data.pending)+' awaiting review','/campaigns'],
    ['Scheduled publications',number(data.scheduled),CalendarDays,'Upcoming queue','/execution'],
    ['Verified publications',number(data.published),CheckCheck,'In reporting window','/execution'],
    [data.environment==='simulation'?'Impressions':'Views',compact(data.metrics.impressions??data.metrics.views),Eye,data.environment==='simulation'?'Simulated data':'Platform reported','/analytics'],
    ['Campaign spend',data.spend.length===1?money(data.spend[0].value,data.spend[0].currency,true):data.spend.length>1?'Mixed':'—',CircleDollarSign,data.spend.length>1?'Multiple currencies':'Creator compensation','/analytics']
  ];
  return <div className="stats">{stats.map(([title,value,Icon,caption,link])=><button className="stat panel" key={title} onClick={()=>go(link)}><span className="stat-label"><Icon size={15}/>{title}</span><strong>{value}</strong><span className="stat-caption">{caption}</span></button>)}</div>;
}
function NetworkHealth({network}){
  const groups=[['Ready','Ready to publish','green'],['Review','Needs review','amber'],['Expired','Expired access','red'],['Disconnected','Disconnected','neutral']].filter(([key],i)=>i===0||network[key]);
  const all=Object.values(network).reduce((a,b)=>a+b,0);
  return <Panel title="Distribution health" action={<button className="icon-btn" aria-label="Open distribution network" onClick={()=>go('/network')}><ArrowUpRight size={17}/></button>} className="network-health">
    {all?<><div className="network-meter">{groups.map(([key,_,tone])=><i key={key} className={tone} style={{width:(network[key]||0)/all*100+'%'}}/>)}</div>
    <div className="network-rows">{groups.map(([key,label,tone])=><button key={key} onClick={()=>go('/network/'+key)}><span><i className={tone}/>{label}</span><b>{number(network[key]||0)}</b></button>)}</div></>:<Empty title="No connected accounts" />}
  </Panel>;
}
export default function Overview({env,refresh,onCreate,days,setDays}){
  const {data,error}=useData(url('/analytics/overview?days='+days,env),refresh,2500);
  if(!data)return <Load error={error}/>;
  const active=data.campaigns.filter(c=>['Approved','Scheduled','Running','Paused','Awaiting Approval'].includes(c.state));
  return <>
    <PageHead title="Operations overview" description="Campaign performance and publishing activity across your workspace."
      actions={<><label className="select-wrap date-select"><CalendarDays size={15}/><select aria-label="Reporting period" value={days} onChange={e=>setDays(Number(e.target.value))}><option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option></select><ChevronDown size={13}/></label><Button tone="primary" icon={Plus} onClick={onCreate}>New campaign</Button></>}/>
    <div className="environment-bar">
      <span className={'mode-tag '+(env==='live'?'live':'')}><Layers3 size={14}/>{env==='simulation'?'SIMULATION MODE':'LIVE MODE'}</span><span>{env==='simulation'?'Fictional accounts and simulated publications.':'Authorised Instagram accounts and provider-reported metrics.'}</span>
      <span className="workspace-status"><i className={data.worker_online&&!data.emergency?'':'offline'}/>{data.emergency?'Publishing stopped':data.worker_online?'System operational':'Worker offline'}</span>
    </div>
    <StatGrid data={data}/>
    <div className="overview-grid">
      <Chart key={env} data={data}/>
      <Panel title="Activity feed" subtitle="Recent events from the workspace" action={<span className="live-dot" title="Updates every few seconds"><i/> LIVE FEED</span>} className="feed-panel">
        <EventList events={data.events.filter(e=>e.kind!=='seed').slice(0,5)} limit={5}/>
        <button className="panel-footer" onClick={()=>go('/execution')}>View execution monitor <ArrowRight size={14}/></button>
      </Panel>
      <Panel title="Active campaigns" subtitle={active.length+' campaigns in flight'} action={<button className="text-button" onClick={()=>go('/campaigns')}>All campaigns <ArrowRight size={15}/></button>} className="campaign-panel">
        <CampaignTable items={active.slice(0,4)} overview/>
      </Panel>
      <div className="side-panels">
        <NetworkHealth network={data.network}/>
        <button className="approval-link panel" onClick={()=>go('/approvals')}><span className="event-icon warning"><ShieldCheck size={16}/></span><span><strong>Approval queue</strong><small>{data.pending} {data.pending===1?'plan needs':'plans need'} review</small></span><ArrowUpRight size={16}/></button>
      </div>
    </div>
  </>;
}
