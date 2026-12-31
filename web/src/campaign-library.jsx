import {BulkActions,useSelection} from './bulk-actions.jsx';
import {useRemember} from './common.jsx';
import React,{useState} from 'react';
import {
  ArrowUpDown,CalendarClock,ChevronDown,ChevronRight,CircleCheck,Clock3,FileText,Filter,
  GitFork,Instagram,Layers,LayoutGrid,List,Megaphone,Plus,Rocket,Search,ShieldCheck,Star,Users,UsersRound
} from 'lucide-react';
import {Badge,Button,Empty,Load,Pager,SearchBox,clock,date,relative} from './common.jsx';
import './campaign-library.css';

const states=['Running','Scheduled','Awaiting Approval','Draft','Planning','Approved','Completed','Failed','Paused','Cancelled'];
const groups={
  All:()=>true,
  Active:c=>['Running','Scheduled','Approved','Planning'].includes(c.state),
  'Needs attention':c=>c.state==='Awaiting Approval'||c.state==='Failed'||c.exceptions>0,
  Drafts:c=>c.state==='Draft',
  Completed:c=>c.state==='Completed',
};
const sorters={
  Priority:()=>0,
  'Recently updated':(a,b)=>b.updated.localeCompare(a.updated),
  'Next scheduled':(a,b)=>(a.next_due||'z').localeCompare(b.next_due||'z'),
  Name:(a,b)=>a.name.localeCompare(b.name),
  Budget:(a,b)=>b.budget-a.budget,
};

function status(c){
  if(c.exceptions)return 'Needs attention';
  if(c.state==='Awaiting Approval'&&c.plan_status==='Blocked')return 'Blocked';
  return c.state;
}

function totals(c){
  if(c.jobs)return c.published+' / '+c.jobs+' published';
  if(c.proposed)return c.proposed+' proposed';
  return c.story_count+' draft post'+(c.story_count===1?'':'s');
}

function timing(c){
  if(c.exceptions)return c.exceptions+' delivery issue'+(c.exceptions===1?'':'s');
  if(c.next_due&&['Running','Scheduled'].includes(c.state))return 'Next '+date(c.next_due)+' · '+clock(c.next_due)+' IST';
  return 'Updated '+relative(c.updated).toLowerCase();
}

// Each miniature follows the campaign from objective to its current delivery stage.
function Pipeline({campaign:c}){
  const multiple=c.account_count>1;
  const Objective={'Product launch':Rocket,'Creator partnerships':UsersRound,'Product education':FileText}[c.objective]||Megaphone;
  const Stage=c.state==='Awaiting Approval'?ShieldCheck:c.state==='Completed'?CircleCheck:c.next_due?CalendarClock:FileText;
  const step=(Icon,x,y,kind)=>(
    <g transform={'translate('+x+' '+y+')'} className={'mini-node '+kind}>
      <rect x="-19" y="-19" width="38" height="38" rx="10"/>
      <Icon x="-10" y="-10" width="20" height="20" strokeWidth={1.85}/>
    </g>
  );
  return <div className="pipe-preview" aria-hidden="true">
    <svg viewBox="0 0 300 120" fill="none">
      <g className="mini-wire">
        <path d="M-56 60H50 M88 60H130"/>
        {multiple?<path d="M170 60C193 60 187 32 212 32H223M170 60C193 60 187 88 212 88H223M261 32H356M261 88H356"/>:<path d="M170 60H223M261 60H356"/>}
      </g>
      {step(Objective,68,60,'objective')}
      {step(multiple?GitFork:Layers,150,60,'routing')}
      {step(Instagram,242,multiple?32:60,'instagram')}
      {multiple&&step(Stage,242,88,'stage')}
    </svg>
  </div>;
}

export function campaignColor(id){
  const n=Number(id.split('-').pop())||0;
  return 'hue-'+(n%6);
}

function CampaignCard({c,starred,toggleStar,selection}){
  return <article className={'library-card '+campaignColor(c.id)} data-selected={selection.ids.has(c.id)}>
    <input className="campaign-select" type="checkbox" aria-label={'Select '+c.id+' '+c.name}
      checked={selection.ids.has(c.id)} onChange={()=>selection.toggle(c.id)}/>
    <a href={'#/campaigns/'+c.id} aria-label={c.name}>
      <Pipeline campaign={c}/>
      <div className="library-summary">
        <div className="library-title"><h2 title={c.name}>{c.name}</h2><Badge>{status(c)}</Badge></div>
        <p><span>{c.brand}</span><i/> {c.objective}</p>
      </div>
      <div className="library-progress">
        <span><Users size={14}/>{c.account_count} account{c.account_count===1?'':'s'}</span>
        <span><Instagram size={14}/>{totals(c)}</span>
      </div>
      <div className="library-time"><Clock3 size={14}/>{timing(c)}<ChevronRight size={15}/></div>
    </a>
    <button className="library-star icon-btn" onClick={()=>toggleStar(c.id)} aria-pressed={starred} aria-label={(starred?'Unstar ':'Star ')+c.name} title={starred?'Remove from starred':'Star campaign'}>
      <Star size={16} fill={starred?'currentColor':'none'}/>
    </button>
  </article>;
}

export default function Campaigns({env,status:data,statusError:error,onCreate,starred,toggleStar,invalidate,toast}){
  const selection=useSelection();
  const [query,setQuery]=useRemember(env+':campaigns:query',''),[group,setGroup]=useRemember(env+':campaigns:group','All'),[filter,setFilter]=useRemember(env+':campaigns:filter','');
  const [sort,setSort]=useRemember(env+':campaigns:sort','Priority'),[page,setPage]=useState(1);
  const [list,setList]=useState(()=>localStorage.getItem('relay-view')==='list');
  if(!data)return <Load error={error}/>;
  const campaigns=data.campaigns;
  const tabs={...groups,Starred:c=>starred.includes(c.id)};
  const items=campaigns.filter(c=>tabs[group](c)&&(!filter||filter===c.state)&&
    [c.name,c.brand,c.id,c.objective].join(' ').toLowerCase().includes(query.trim().toLowerCase())).sort(sorters[sort]);
  const current=Math.min(page,Math.ceil(items.length/12)||1);
  const changeGroup=value=>{selection.clear();setGroup(value);setPage(1);setFilter('');};
  const view=value=>{setList(value);localStorage.setItem('relay-view',value?'list':'grid');};
  return <section className="library">
    <header className="library-head"><h1>Campaigns</h1><Button icon={Plus} tone="primary" onClick={onCreate}>New campaign</Button></header>
    <div className="library-tabs" aria-label="Campaign groups">
      {Object.entries(tabs).map(([key,test])=><button key={key} onClick={()=>changeGroup(key)} aria-pressed={group===key}>
        {key==='Starred'&&<Star size={14}/>} {key}<span>{campaigns.filter(test).length}</span></button>)}
    </div>
    <div className="library-tools">
      <SearchBox placeholder="Search campaigns…" value={query} onChange={v=>{selection.clear();setQuery(v);setPage(1);}}/>
      <label className="select-tool"><Filter size={15}/><select aria-label="Campaign status" value={filter} onChange={e=>{changeGroup('All');setFilter(e.target.value);}}>
        <option value="">Status</option>{states.map(name=><option key={name}>{name}</option>)}</select><ChevronDown size={14}/></label>
      <label className="select-tool"><ArrowUpDown size={15}/><select aria-label="Sort campaigns" value={sort} onChange={e=>{setPage(1);setSort(e.target.value);}}>
        {Object.keys(sorters).map(name=><option key={name}>{name}</option>)}</select><ChevronDown size={14}/></label>
      <div className="library-views"><button className="icon-btn" aria-label="Grid view" title="Grid view" aria-pressed={!list} onClick={()=>view(false)}><LayoutGrid size={16}/></button>
        <button className="icon-btn" aria-label="List view" title="List view" aria-pressed={list} onClick={()=>view(true)}><List size={18}/></button></div>
    </div>
    {error&&<p className="notice warning" role="alert">Refresh failed. Showing the last available campaigns.</p>}
    <BulkActions campaigns {...{env,items,selection,invalidate,toast}} filtered={!!(query||filter||group!=='All')} afterChange={()=>setPage(1)}/>
    {items.length?<div className={list?'library-list':'library-grid'}>
      {items.slice((current-1)*12,current*12).map(c=><CampaignCard selection={selection} key={c.id} c={c} starred={starred.includes(c.id)} toggleStar={toggleStar}/>)}
      {!list&&!filter&&!query&&group==='All'&&items.length<12&&<button className="new-tile" onClick={onCreate}><span><Plus size={22}/></span>Create a campaign</button>}
    </div>:<div className="library-empty">
      <Empty icon={campaigns.length?Search:GitFork} title={!campaigns.length?'Start your first campaign':group==='Starred'?'No starred campaigns':'No matching campaigns'}
        text={!campaigns.length?'Create a workspace to draft posts and schedule delivery.':group==='Starred'?'Star a campaign to keep it here.':'Change your search or clear your filters.'}/>
      <Button onClick={campaigns.length?()=>{changeGroup('All');setQuery('');}:onCreate}>{campaigns.length?'Show all campaigns':'Create campaign'}</Button>
    </div>}
    {items.length>12&&<Pager page={current} total={items.length} setPage={setPage}/>}
  </section>;
}
