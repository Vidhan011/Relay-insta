import React, { useEffect, useState } from 'react';
import { Activity, ArrowDownRight, ArrowRight, ArrowUpRight, AudioLines, BadgeCheck, Box, CalendarDays, ChartNoAxesCombined, Check, ChevronDown, ChevronsUpDown, CircleHelp, Command, Dot, Ellipsis, FileImage, GitFork, Globe, Hexagon, LayoutGrid, ListFilter, MessageSquare, Network, Plus, Radio, Search, Settings2, ShieldCheck, TriangleAlert, X, Zap } from 'lucide-react';

export { Activity, ArrowDownRight, ArrowRight, ArrowUpRight, AudioLines, BadgeCheck, Box, CalendarDays, ChartNoAxesCombined, Check, ChevronDown, ChevronsUpDown, CircleHelp, Command, Dot, Ellipsis, FileImage, GitFork, Globe, Hexagon, LayoutGrid, ListFilter, Network, Plus, Radio, Search, Settings2, ShieldCheck, TriangleAlert, X, Zap };
export const API = '/api/v1';
export const go = path => { window.location.hash = path; };
export const url = (path, env) => path+(path.includes('?') ? '&' : '?')+'environment='+env;
export async function api(path, method='GET', data) {
  const form=data instanceof FormData;
  const options={ method, headers: method==='GET' ? {} : {'X-Relay-Action':'1',...(!form&&{'Content-Type':'application/json'})} };
  if(method!=='GET') options.body=form?data:JSON.stringify(data??{});
  const res=await fetch(API+path,options);
  let body;
  try { body=await res.json(); } catch {
    throw Error('The workspace returned an unexpected response.');
  }
  if(!res.ok) throw Error(body.error||'This action could not be completed.');
  return body;
}
export function useData(path, refresh=0, poll=0){
  const [result,set]=useState({path:null,data:null,error:''});
  useEffect(()=>{
    if(!path) return;
    let active=true;
    const get=()=>api(path).then(res=>{if(active)set({path,data:res,error:''});}).catch(err=>{if(active)set(prev=>({path,data:prev.path===path?prev.data:null,error:err.message}));});
    get();
    const timer=poll?setInterval(get,poll):null;
    return()=>{active=false;clearInterval(timer);};
  },[path,refresh,poll]);
  return result.path===path?result:{data:null,error:''};
}
export function Logo({size=23}) {
  return <svg className="mark" width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden><path d="M2 16.5 11 3h5L7 16.5H2Z" fill="currentColor"/><path d="M9 21 18 7.5h4.5L13.5 21H9Z" fill="currentColor"/><path d="M12.3 16.5h7.4L17 21h-7.7" fill="currentColor"/></svg>;
}
export const NAV=[
  ['WORKSPACE', [
    ['overview','Overview',LayoutGrid],['campaigns','Campaigns',Radio],['network','Distribution Network',Network],['creative','Creative Studio',FileImage],['audiences','Audience Intelligence',Globe],['execution','Execution Monitor',Activity],['analytics','Analytics',ChartNoAxesCombined],
  ]],
  ['INTELLIGENCE',[['agent-chat','Agent Chat',MessageSquare],['intelligence','Network Intelligence',Network],['orchestrator','Orchestrator',GitFork],['agents','Agent Activity',AudioLines],['memory','Knowledge & Memory',Box]]],
  ['MANAGEMENT',[['brands','Brands',Hexagon],['approvals','Approvals',ShieldCheck],['integrations','Integrations',Zap],['settings','Settings',Settings2]]]
];
const compactFormat=new Intl.NumberFormat('en',{notation:'compact',maximumFractionDigits:2});
export const compact=n=>n==null?'—':compactFormat.format(n);
export const number=n=>n==null?'—':new Intl.NumberFormat('en-IN').format(n);
export const date=(s,opts={month:'short',day:'numeric'})=>s?new Date(s).toLocaleDateString('en-IN',{...opts,timeZone:'Asia/Kolkata'}):'—';
export const clock=s=>s?new Date(s).toLocaleTimeString('en-IN',{hour:'2-digit',minute:'2-digit',timeZone:'Asia/Kolkata',hour12:false}):'—';
export const money=(n,code='INR',short=false)=>{
  if(n==null)return '—';
  if(short){
    if(code==='INR'&&n>=10000000)return '₹'+(n/10000000).toFixed(1).replace(/\.0$/,'')+'L';
    return new Intl.NumberFormat('en-IN',{style:'currency',currency:code,notation:'compact',maximumFractionDigits:1}).format(n/100);
  }
  return new Intl.NumberFormat('en-IN',{style:'currency',currency:code,maximumFractionDigits:0}).format(n/100);
};
export function relative(time){
  if(!time)return '—';
  const minutes=Math.max(0,Math.floor((Date.now()-new Date(time))/60000));
  return minutes<1?'Just now':minutes<60?minutes+'m ago':minutes<1440?Math.floor(minutes/60)+'h ago':date(time);
}
export const statusTone=s=>['Ready','Approved','Completed','Verified','Running','Operational'].includes(s)?'green':['Scheduled','Queued','Processing','Planning'].includes(s)?'blue':['Awaiting Approval','Pending','Paused','Retry scheduled','Review','Blocked'].includes(s)?'amber':['Expired','Failed','Unknown outcome','Disconnected'].includes(s)?'red':'neutral';
export function Badge({children,tone,dot=true}){return <span className={'badge '+(tone||statusTone(children))}>{dot&&<i/>}{children}</span>;}
export function Button({icon:Icon,children,tone='',className='',...props}){return <button className={'button '+tone+' '+className} {...props}>{Icon&&<Icon size={16}/>} {children}</button>;}
export function LinkButton({icon:Icon,children,href, ...props}){return <a className="button" href={href} {...props}>{Icon&&<Icon size={16}/>} {children}</a>;}
export function PageHead({title,description,actions,label}){return <div className="page-head"><div>{label&&<div className="section-label">{label}</div>}<h1>{title}</h1>{description&&<p>{description}</p>}</div>{actions&&<div className="actions">{actions}</div>}</div>;}
export function Panel({title,subtitle,action,className='',children}){return <section className={'panel '+className}>{title&&<header className="panel-header"><div><h2>{title}</h2>{subtitle&&<p>{subtitle}</p>}</div>{action}</header>}{children}</section>;}
export function Empty({icon:Icon=CircleHelp,title='Nothing to show',text}){return <div className="empty"><span><Icon size={20}/></span><strong>{title}</strong>{text&&<p>{text}</p>}</div>;}
export function Load({error}){return error?<Empty icon={TriangleAlert} title="Workspace unavailable" text={error}/>:<div role="status" className="load"><i/>Loading workspace…</div>;}
export function Tabs({values,value,onChange}){return <div className="tabs" aria-label="Views">{values.map(name=><button type="button" key={name} className={name===value?'selected':''} onClick={()=>onChange(name)}>{name}</button>)}</div>;}
export function Field({label,children,help}){return <label className="field"><span>{label}</span>{children}{help&&<small>{help}</small>}</label>;}
export function SearchBox({value,onChange,placeholder='Search…',...props}){return <label className="searchbox"><Search size={16}/><input type="search" value={value} onChange={e=>onChange(e.target.value)} placeholder={placeholder} aria-label={placeholder} {...props}/></label>;}
export function Modal({title,description,children,onClose,wide=false}){
  useEffect(()=>{const fn=e=>{if(e.key==='Escape') onClose();}; window.addEventListener('keydown',fn);return()=>window.removeEventListener('keydown',fn);},[onClose]);
  return <div className="overlay" onMouseDown={e=>e.target===e.currentTarget&&onClose()}><div className={'dialog '+(wide?'wide':'')} role="dialog" aria-modal="true" aria-label={title}><header><div><h2>{title}</h2>{description&&<p>{description}</p>}</div><button className="icon-btn" aria-label="Close dialog" onClick={onClose}><X size={18}/></button></header>{children}</div></div>;
}
export function Drawer({title,subtitle,onClose,children}){return <div className="overlay draw-overlay" onMouseDown={e=>e.target===e.currentTarget&&onClose()}><aside className="drawer" aria-label={title}><header><div><h2>{title}</h2>{subtitle&&<p>{subtitle}</p>}</div><button className="icon-btn" onClick={onClose} aria-label="Close inspector"><X size={19}/></button></header><div className="draw-content">{children}</div></aside></div>;}
export function BrandIcon({brand,size}){const word=(brand||'Relay').split(' ');const label=word.length>1?word.slice(0,2).map(s=>s[0]).join(''):word[0].slice(0,2);return <span className={'brand-icon brand-'+((brand||'').length%5)} style={size?{width:size,height:size}:undefined}>{label.toUpperCase()}</span>;}
export function Pager({page,setPage,total,size=12}){const pages=Math.max(1,Math.ceil(total/size));return <div className="pager"><span>{total?((page-1)*size+1)+'–'+Math.min(page*size,total)+' of '+total:'0 results'}</span><div><Button type="button" disabled={page<=1} onClick={()=>setPage(page-1)}>Previous</Button><Button type="button" disabled={page>=pages} onClick={()=>setPage(page+1)}>Next</Button></div></div>;}
export function Definition({entries}){return <dl className="definitions">{entries.map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value??'—'}</dd></div>)}</dl>;}
export function DataTable({columns,children,className=''}){return <div className={'table-scroll '+className}><table><thead><tr>{columns.map(label=><th key={label}>{label}</th>)}</tr></thead><tbody>{children}</tbody></table></div>;}
