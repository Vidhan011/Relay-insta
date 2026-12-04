import React,{useCallback,useEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import { ArrowRight, Bell, Check, ChevronDown, ChevronRight, ChevronsUpDown, CircleAlert, Command, Layers3, Menu, Moon, Plus, Search, Sun, X } from 'lucide-react';
import { api, Badge, Button, Empty, Field, go, Load, Logo, Modal, NAV, SearchBox, url, useData } from './common.jsx';
import Overview,{EventList} from './overview.jsx';
import Campaigns,{Builder,CampaignDetail} from './campaigns.jsx';
import Network,{AccountInspector} from './network.jsx';
import NetworkIntelligence from './network-intelligence.jsx';
import AgentChat from './agent-chat.jsx';
import Creative,{AssetInspector} from './creative.jsx';
import { Analytics, Approvals, Audience, BrandDirectory, Execution, Intelligence, Integrations, JobInspector, Memory, Settings } from './operations.jsx';
import './styles.css';

const flat=NAV.flatMap(([group,items])=>items.map(item=>[...item,group]));
function getRoute(){return (location.hash.slice(1)||'/overview').replace(/^\//,'').split('/').map(p=>decodeURIComponent(p));}
function useRoute(){
  const [route,setRoute]=useState(getRoute);
  useEffect(()=>{const read=()=>{setRoute(getRoute());window.scrollTo(0,0);};window.addEventListener('hashchange',read);return()=>window.removeEventListener('hashchange',read);},[]);
  return route;
}
function Palette({env,onClose,onCreate,onAccount,onAsset}){
  const [query,setQuery]=useState(''),[active,setActive]=useState(0);
  const campaigns=useData(url('/campaigns',env)).data||[], accounts=useData(url('/accounts',env)).data||[], assets=useData('/assets').data||[];
  const options=[
    {key:'new',label:'Create campaign',type:'Action',Icon:Plus,action:onCreate},
    ...flat.map(([id,title,Icon])=>({key:id,label:title,type:'Navigate',Icon,action:()=>go('/'+id)})),
    ...campaigns.map(c=>({key:c.id,label:c.name,detail:c.id+' '+c.brand,type:'Campaign',action:()=>go('/campaigns/'+c.id)})),
    ...accounts.map(a=>({key:a.id,label:a.name,detail:a.handle+' '+a.market,type:'Account',action:()=>onAccount(a.id)})),
    ...assets.map(a=>({key:a.id,label:a.name,detail:a.media_type,type:'Asset',action:()=>onAsset(a.id)}))
  ];
  const matches=options.filter(item=>[item.label,item.detail,item.type].join(' ').toLowerCase().includes(query.toLowerCase())).slice(0,12);
  const select=item=>{if(!item)return;onClose();item.action();};
  return <div className="overlay palette-wrap" onMouseDown={e=>e.currentTarget===e.target&&onClose()}><div className="palette" role="dialog" aria-modal="true" aria-label="Command palette">
    <div className="command-input"><Search size={20}/><input autoFocus value={query} onChange={e=>{setQuery(e.target.value);setActive(0);}} placeholder="Search campaigns, accounts, assets…" aria-label="Command search" onKeyDown={e=>{
      if(e.key==='Escape')onClose();
      if(e.key==='ArrowDown'){e.preventDefault();setActive(i=>Math.min(matches.length-1,i+1));}
      if(e.key==='ArrowUp'){e.preventDefault();setActive(i=>Math.max(0,i-1));}
      if(e.key==='Enter')select(matches[active]);
    }}/><button type="button" className="kbd" onClick={onClose}>Esc</button></div>
    <div className="palette-results"><span className="section-label">{query?'SEARCH RESULTS':'QUICK ACTIONS'}</span>
      {matches.map((item,i)=><button type="button" className={i===active?'focus':''} key={item.key} onMouseEnter={()=>setActive(i)} onClick={()=>select(item)}>{item.Icon?<item.Icon size={16}/>:<ChevronRight size={16}/>}<span>{item.label}</span><small>{item.type}</small></button>)}
      {!matches.length&&<Empty title="No matching results"/>}</div>
    <div className="palette-footer"><kbd>↑</kbd><kbd>↓</kbd> Navigate <kbd>↵</kbd> Select</div>
  </div></div>;
}
function Sidebar({page,environment,setEnv,theme,setTheme,status,open,close,profile,showProfile}){
  return <aside className={'sidebar '+(open?'mobile-open':'')}>
    <a className="wordmark" href="#/overview" aria-label="Relay overview" onClick={close}><Logo/><span>RELAY</span></a>
    <button className="workspace-picker" onClick={()=>go('/settings')}><span className="workspace-icon"><Logo size={16}/></span><span><b>Relay Studio</b><small>Campaign workspace</small></span><ChevronsUpDown size={15} className="muted"/></button>
    <nav className="nav" aria-label="Workspace navigation">{NAV.map(([group,items])=><div className="nav-group" key={group}><div className="nav-title">{group}</div>
      {items.map(([id,label,Icon])=><a className={id===page?'current':''} href={'#/'+id} key={id} aria-current={id===page?'page':undefined} onClick={close}><Icon size={16}/><span>{label}</span>{id==='approvals'&&status?.pending>0&&<small className="nav-counter">{status.pending}</small>}</a>)}
    </div>)}</nav>
    <div className="sidebar-footer">
      <label className="environment-switch"><Layers3 size={15}/><select aria-label="Workspace environment" value={environment} onChange={e=>setEnv(e.target.value)}><option value="simulation">Simulation environment</option><option value="live">Live environment</option></select><ChevronDown size={13}/></label>
      <div className="account-footer"><button className="profile-trigger" onClick={showProfile}><span className="avatar">OP</span><span><b>Workspace operator</b><small>{profile?.demo?'Demo workspace':'Private workspace'}</small></span></button><button className="icon-btn" onClick={()=>setTheme(theme==='dark'?'light':'dark')} aria-label={theme==='dark'?'Switch to light theme':'Switch to dark theme'}>{theme==='dark'?<Sun size={16}/>:<Moon size={16}/>}</button></div>
    </div>
  </aside>;
}
function SignIn({onSignIn}){
  const [password,set]=useState(''),[error,setError]=useState('');
  return <div className="login"><form className="panel form-grid" onSubmit={async e=>{e.preventDefault();try{await api('/session','POST',{password});onSignIn();}catch(err){setError(err.message);}}}><a className="wordmark" href="#/overview"><Logo/><span>RELAY</span></a><h1>Open your workspace</h1><Field label="Workspace password"><input autoFocus required type="password" value={password} onChange={e=>set(e.target.value)}/></Field>{error&&<div className="form-error">{error}</div>}<Button type="submit" tone="primary">Sign in</Button></form></div>;
}
function App(){
  const [page,id,tab]=useRoute(),[env,setEnvRaw]=useState(()=>localStorage.getItem('relay-env')||'simulation'),[theme,setThemeRaw]=useState(()=>localStorage.getItem('relay-theme')||'dark');
  const [refresh,bump]=useState(0),[dialog,setDialog]=useState(null),[drawer,setDrawer]=useState(null),[palette,setPalette]=useState(false),[notice,setNotice]=useState(null),[days,setDays]=useState(30),[mobile,setMobile]=useState(false);
  const timeout=useRef();
  const [sessionRefresh,setSessionRefresh]=useState(0);
  const session=useData('/session',sessionRefresh);
  const status=useData(session.data?.authenticated?url('/analytics/overview',env):null,refresh,3000).data;
  const invalidate=useCallback(()=>bump(i=>i+1),[]);
  const toast=useCallback((text,error=false)=>{clearTimeout(timeout.current);setNotice({text,error});timeout.current=setTimeout(()=>setNotice(null),4200);},[]);
  const setEnv=value=>{setEnvRaw(value);localStorage.setItem('relay-env',value);setDialog(null);setDrawer(null);};
  const setTheme=value=>{setThemeRaw(value);localStorage.setItem('relay-theme',value);};
  useEffect(()=>{document.documentElement.dataset.theme=theme;},[theme]);
  useEffect(()=>{
    const keys=e=>{
      if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'){e.preventDefault();setPalette(p=>!p);}
      if(e.key==='Escape'){setMobile(false);setDrawer(null);}
    };
    window.addEventListener('keydown',keys);
    return()=>window.removeEventListener('keydown',keys);
  },[]);
  const onCreate=()=>setDialog({kind:'create'}), onEdit=cp=>setDialog({kind:'create',cp}), onAsset=id=>setDrawer({kind:'asset',id}), onJob=id=>setDrawer({kind:'job',id}), onAccount=id=>setDrawer({kind:'account',id});
  if(!session.data)return <Load error={session.error}/>;
  if(!session.data.authenticated)return <SignIn onSignIn={()=>setSessionRefresh(i=>i+1)}/>;
  const nav=flat.find(([k])=>k===page)||flat[0],[, label,, group]=nav;
  const shared={env,refresh,invalidate,toast,onCreate,onEdit,onJob,onAsset,onAccount};
  let content;
  switch(page){
    case 'campaigns':content=id?<CampaignDetail key={id} cid={id} tab={tab} {...shared}/>:<Campaigns {...shared}/>;break;
    case 'agent-chat':content=<AgentChat {...shared}/>;break;
    case 'intelligence':content=<NetworkIntelligence {...shared}/>;break;
    case 'network':content=<Network key={id||'network'} subroute={id} {...shared}/>;break;
    case 'creative':content=<Creative {...shared}/>;break;
    case 'audiences':content=<Audience {...shared}/>;break;
    case 'execution':content=<Execution {...shared}/>;break;
    case 'analytics':content=<Analytics {...shared}/>;break;
    case 'agents':case 'orchestrator':content=<Intelligence mode={page} {...shared}/>;break;
    case 'memory':content=<Memory {...shared}/>;break;
    case 'brands':content=<BrandDirectory {...shared}/>;break;
    case 'approvals':content=<Approvals {...shared}/>;break;
    case 'integrations':content=<Integrations {...shared}/>;break;
    case 'settings':content=<Settings {...shared} setEnv={setEnv} theme={theme} setTheme={setTheme}/>;break;
    default:content=<Overview {...shared} days={days} setDays={setDays}/>;
  }
  const inspectorProps={...shared,id:drawer?.id,close:()=>setDrawer(null)};
  return <div className="layout">
    {mobile&&<div className="mobile-scrim" onClick={()=>setMobile(false)}/>}
    <Sidebar page={nav[0]} environment={env} setEnv={setEnv} theme={theme} setTheme={setTheme} status={status} open={mobile} close={()=>setMobile(false)} profile={session.data} showProfile={()=>setDialog({kind:'profile'})}/>
    <main className="main"><header className="topbar">
      <div className="breadcrumb"><button className="icon-btn mobile-menu" aria-label="Open navigation" onClick={()=>setMobile(true)}><Menu size={20}/></button><span>{group.charAt(0)+group.slice(1).toLowerCase()}</span><ChevronRight size={14}/><a href={'#/'+nav[0]}>{label}</a>{page==='campaigns'&&id&&<><ChevronRight size={14}/><span className="mono">{id}</span></>}</div>
      <div className="top-actions"><button className="global-search" type="button" onClick={()=>setPalette(true)}><Search size={15}/><span>Quick search</span><kbd>{navigator.platform.includes('Mac')?'⌘':'Ctrl'} K</kbd></button>
        <span className="top-divider"/><button className="icon-btn notification" type="button" aria-label="Notifications" onClick={()=>setDialog({kind:'notifications'})}><Bell size={17}/>{status?.pending>0&&<i/>}</button></div>
    </header><div className="main-content" key={env}>{content}</div></main>
    {dialog?.kind==='create'&&<Modal wide title={dialog.cp?'Edit campaign':'New campaign'} description={env==='simulation'?'Simulation environment':'Live Instagram environment'} onClose={()=>setDialog(null)}><Builder env={env} existing={dialog.cp} onClose={()=>setDialog(null)} onDone={cid=>{setDialog(null);invalidate();go('/campaigns/'+cid);toast(dialog.cp?'Campaign updated.':'Campaign saved.');}}/></Modal>}
    {dialog?.kind==='notifications'&&<Modal title="Workspace notifications" onClose={()=>setDialog(null)}><EventList events={status?.events||[]} limit={6} onSelect={e=>{setDialog(null);if(e.job_id)onJob(e.job_id);else go(e.campaign_id?'/campaigns/'+e.campaign_id+'/Activity':'/execution');}}/></Modal>}
    {dialog?.kind==='profile'&&<Modal title="Workspace operator" description={session.data.demo?'Local demonstration user':'Password-protected workspace'} onClose={()=>setDialog(null)}><div className="dialog-body stack"><p>Relay Studio · {env==='simulation'?'Simulation environment':'Live Instagram environment'}</p><Button onClick={()=>{setDialog(null);go('/settings');}}>Workspace settings</Button></div></Modal>}
    {drawer?.kind==='asset'&&<AssetInspector key={drawer.id} {...inspectorProps}/>}
    {drawer?.kind==='job'&&<JobInspector key={drawer.id} {...inspectorProps}/>}
    {drawer?.kind==='account'&&<AccountInspector key={drawer.id} {...inspectorProps}/>}
    {palette&&<Palette env={env} onClose={()=>setPalette(false)} onCreate={onCreate} onAsset={onAsset} onAccount={onAccount}/>}
    {notice&&<div className={'toast '+(notice.error?'error':'')} role={notice.error?'alert':'status'}>{notice.error?<CircleAlert size={18}/>:<Check size={18}/>}<span>{notice.text}</span><button className="icon-btn" onClick={()=>setNotice(null)} aria-label="Dismiss notification"><X size={16}/></button></div>}
  </div>;
}

createRoot(document.getElementById('root')).render(<App/>);
