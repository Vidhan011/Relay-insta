import React,{useMemo,useState} from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Badge, Button, date, Empty, Panel, SearchBox, Tabs } from './common.jsx';

const DAY=86400000, IST=19800000;
const iso=epoch=>new Date(epoch).toISOString().slice(0,10);
const localDay=timestamp=>Math.floor((new Date(timestamp).getTime()+IST)/DAY)*DAY;
const VIEW=['Timeline','Month','Week','Day'];

function dayRange(anchor,view){
  const d=new Date(anchor);
  if(view==='Day')return [anchor,anchor];
  if(view==='Week'){
    const start=anchor-((d.getUTCDay()+6)%7)*DAY;
    return [start,start+6*DAY];
  }
  const month=Date.UTC(d.getUTCFullYear(),d.getUTCMonth(),1);
  const first=month-((new Date(month).getUTCDay()+6)%7)*DAY;
  const last=Date.UTC(d.getUTCFullYear(),d.getUTCMonth()+1,0);
  return [first,last+(6-((new Date(last).getUTCDay()+6)%7))*DAY];
}
const monthOf=epoch=>new Date(epoch).getUTCMonth();

export default function PublicationSchedule({assignments,jobs,onJob,onAsset}){
  const [view,setView]=useState('Timeline'),[filter,setFilter]=useState(''),[q,setQ]=useState('');
  const first=assignments[0]?.scheduled;
  const [anchor,setAnchor]=useState(()=>localDay(first||Date.now()));
  const [selected,setSelected]=useState(null);
  const rows=useMemo(()=>{
    const byId=new Map(jobs.map(job=>[job.assignment_id,job]));
    return assignments.map(a=>{
      const job=byId.get(a.id),timestamp=job?.due||a.scheduled;
      return {...a,job,timestamp,day:localDay(timestamp),state:job?.state||'Proposed'};
    }).sort((a,b)=>a.timestamp.localeCompare(b.timestamp));
  },[assignments,jobs]);
  const filtered=rows.filter(r=>(!filter||r.state===filter)&&[r.account,r.handle,r.asset].join(' ').toLowerCase().includes(q.toLowerCase()));
  const states=[...new Set(rows.map(r=>r.state))].sort();
  const [start,end]=dayRange(anchor,view);
  const days=Array.from({length:Math.round((end-start)/DAY)+1},(_,i)=>start+i*DAY);
  const label=view==='Month'?date(iso(anchor),{month:'long',year:'numeric'}):view==='Week'?`${date(iso(start))} – ${date(iso(end))}`:date(iso(anchor),{weekday:'short',month:'short',day:'numeric'});
  const grouped=new Map();
  for(const row of filtered){
    if(!grouped.has(row.day))grouped.set(row.day,[]);
    grouped.get(row.day).push(row);
  }
  function move(delta){
    setSelected(null);
    if(view==='Month'){
      const d=new Date(anchor);
      setAnchor(Date.UTC(d.getUTCFullYear(),d.getUTCMonth()+delta,1));
    }else setAnchor(anchor+delta*(view==='Week'?7:1)*DAY);
  }
  function rowCard(r){
    return <button type="button" className="schedule-card" key={r.id} onClick={()=>r.job?onJob(r.job.id):onAsset(r.asset_id)}>
      <span className="mono">{date(r.timestamp,{hour:'2-digit',minute:'2-digit'})}</span><span><strong>{r.account}</strong><small>{r.asset}</small></span><Badge>{r.state}</Badge>
    </button>;
  }
  return <Panel title="Publication schedule" subtitle="All times in Asia/Kolkata (IST)">
    <div className="schedule-tabs"><Tabs values={VIEW} value={view} onChange={next=>{setView(next);setSelected(null);if(first&&view==='Timeline')setAnchor(localDay(first));}}/></div>
    <div className="toolbar schedule-toolbar">
      {view!=='Timeline'&&<div className="inline"><Button icon={ChevronLeft} aria-label="Previous period" onClick={()=>move(-1)}/><strong>{label}</strong><Button icon={ChevronRight} aria-label="Next period" onClick={()=>move(1)}/><Button onClick={()=>{setAnchor(localDay(Date.now()));setSelected(null);}}>Today</Button></div>}
      <SearchBox placeholder="Search creators or assets…" value={q} onChange={setQ}/>
      <select aria-label="Publication state" value={filter} onChange={e=>setFilter(e.target.value)}><option value="">All states</option>{states.map(k=><option key={k}>{k}</option>)}</select>
    </div>
    {['Month','Week'].includes(view)&&<div className="calendar">
      <div className="calendar-weekdays">{['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].map(day=><span key={day}>{day}</span>)}</div>
      <div className={'calendar-grid '+view.toLowerCase()}>{days.map(day=>{
        const list=grouped.get(day)||[];
        return <button title={date(iso(day))+': '+list.length+' publications'} key={day} onClick={()=>setSelected(selected===day?null:day)}
          className={[selected===day?'selected':'',view==='Month'&&monthOf(day)!==monthOf(anchor)?'other-month':''].join(' ')}>
          <b>{new Date(day).getUTCDate()}</b>{list.length>0&&<small>{list.length} {list.length!==1?'jobs':'job'}</small>}
        </button>;
      })}</div>
    </div>}
    {view==='Timeline'?(filtered.length?<div className="schedule-list">{[...grouped].map(([day,list])=><div key={day}><h3>{date(iso(day),{weekday:'long',month:'short',day:'numeric'})}</h3>{list.map(rowCard)}</div>)}</div>:<Empty title="No matching publications"/>):
      (view==='Day'||selected!==null)&&<div className="schedule-list">{(grouped.get(view==='Day'?anchor:selected)||[]).length?
        (grouped.get(view==='Day'?anchor:selected)||[]).map(rowCard):<Empty title="No publications on this date"/>}</div>}
  </Panel>;
}
