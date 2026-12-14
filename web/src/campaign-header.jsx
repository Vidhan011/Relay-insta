import React,{useEffect,useRef,useState} from 'react';
import {Activity,BarChart3,Bot,CalendarDays,CalendarRange,Check,ChevronDown,Files,GitBranch,Images,LayoutDashboard,Network,PanelRight,PenLine,ScrollText,ShieldCheck,Star,Workflow} from 'lucide-react';
import {Badge,Button,go} from './common.jsx';

const tabs={Storyboard:Workflow,Timeline:CalendarRange,Agents:Bot};
const sections=[
  {Overview:LayoutDashboard,Strategy:GitBranch,Distribution:Network,Creatives:Images},
  {Schedule:CalendarDays,Approvals:ShieldCheck,Execution:Activity,Performance:BarChart3,Activity:ScrollText}
];

export function CampaignHeader({cp,tab,run,working,primary,command,action,onEdit,starred,toggleStar}){
  const [menu,setMenu]=useState(false);
  const dropdown=useRef(null),trigger=useRef(null);
  useEffect(()=>{
    if(!menu)return;
    function outside(e){if(!dropdown.current?.contains(e.target))setMenu(false);}
    function escape(e){if(e.key==='Escape'){setMenu(false);trigger.current?.focus();}}
    window.addEventListener('pointerdown',outside);
    window.addEventListener('keydown',escape);
    return ()=>{window.removeEventListener('pointerdown',outside);window.removeEventListener('keydown',escape);};
  },[menu]);
  function navigate(next){
    setMenu(false);
    go('/campaigns/'+cp.id+(next==='Storyboard'?'':'/'+next));
  }
  const selected=starred.includes(cp.id);
  const blocked=run?.status==='Blocked'&&cp.state==='Awaiting Approval';
  const warn=blocked||cp.state==='Planning';
  return <>
    <header className="campaign-heading">
      <div className="campaign-name">
        <h1 title={cp.name}>{cp.name}</h1>
        <button className="icon-btn" aria-label="Star campaign" aria-pressed={selected} onClick={()=>toggleStar(cp.id)}><Star size={16} fill={selected?'currentColor':'none'}/></button>
        <Badge>{blocked?'Blocked':cp.state}</Badge>
      </div>
      <div className="campaign-modes">
        {Object.entries(tabs).map(([name,Icon])=><button key={name} aria-pressed={name===tab} onClick={()=>navigate(name)}><Icon size={16}/>{name}</button>)}
      </div>
      <div className="campaign-actions">
        <div ref={dropdown} className="campaign-menu">
          <Button ref={trigger} aria-expanded={menu} aria-label="Campaign details" onClick={()=>setMenu(!menu)}><PanelRight size={15}/><span>{tab in tabs?'Details':tab}</span><ChevronDown size={14}/></Button>
          {menu&&<div className="campaign-dropdown">
            {cp.workflow.actions.includes('edit')&&<button onClick={()=>{setMenu(false);onEdit(cp);}}><PenLine size={16}/>Edit campaign</button>}
            {sections.map((group,i)=><div key={i}>{Object.entries(group).map(([name,Icon])=>
              <button key={name} aria-current={name===tab?'page':undefined} onClick={()=>navigate(name)}><Icon size={16}/>{name}{tab===name&&<Check size={15}/>}</button>)}</div>)}
            <div><button disabled={working} onClick={()=>{setMenu(false);action('duplicate');}}><Files size={16}/>Duplicate brief</button></div>
          </div>}
        </div>
        {primary&&<Button tone={['pause','generate-plan'].includes(command)?'':'primary'} icon={primary[1]} disabled={working} onClick={()=>action(command)}>{primary[0]}</Button>}
      </div>
    </header>
    {(warn||!(tab in tabs))&&<div className={'campaign-guidance notice'+(blocked?' warning':'')}>
      <GitBranch size={16}/><span>{run&&<strong>Plan v{run.version} · </strong>}{blocked?run.output.blockers[0]:cp.workflow.guidance}</span>
      {blocked&&<div className="inline">{tab!=='Strategy'&&<button className="text-button" onClick={()=>navigate('Strategy')}>Review blockers</button>}
        <button className="text-button" onClick={()=>onEdit(cp)}>Edit campaign</button>
        <Button disabled={working} onClick={()=>action('generate-plan')}>Recheck</Button></div>}
    </div>}
  </>;
}
