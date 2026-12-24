import React,{useCallback,useEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import { Bell, Blocks, Check, ChevronDown, ChevronRight, CircleAlert, Ellipsis, FlaskConical, Images, Layers3, Menu, MessagesSquare, Moon, PanelLeftClose, PanelLeftOpen, Plus, Search, Settings as SettingsIcon, Sun, Workflow, X } from 'lucide-react';
import { api, Button, Empty, Field, go, Load, Logo, Modal, NAV, url, useData, useDialog } from './common.jsx';
import Overview,{EventList} from './overview.jsx';
import Campaigns,{campaignColor} from './campaign-library.jsx';
import {Builder,CampaignDetail} from './campaigns.jsx';
import Network,{AccountInspector} from './network.jsx';
import Creative,{AssetInspector} from './creative.jsx';
import Studio,{DraftInspector} from './studio.jsx';
import Engagement from './engagement.jsx';
import { Analytics, Approvals, Audience, BrandDirectory, Execution, Intelligence, Integrations, JobInspector, Memory, Settings } from './operations.jsx';
import {NewWorkspace} from './storyboard.jsx';
import './styles.css';
import './workspace.css';

const flat=NAV.flatMap(([group,items])=>items.map(item=>[...item,group]));
function getRoute(){return (location.hash.slice(1)||'/campaigns').replace(/^\//,'').split('/').map(p=>decodeURIComponent(p));}
function useRoute(){
  const [route,setRoute]=useState(getRoute);
  useEffect(()=>{const read=()=>{setRoute(getRoute());window.scrollTo(0,0);};window.addEventListener('hashchange',read);return()=>window.removeEventListener('hashchange',read);},[]);
  return route;
}
function Palette({env,onClose,onCreate,onAccount,onAsset}){
  const ref=useDialog(onClose);
  const [query,setQuery]=useState(''),[active,setActive]=useState(0);
  const campaigns=useData(url('/campaigns',env)).data||[], accounts=useData(url('/accounts',env)).data||[], assets=useData('/assets').data||[];
  const options=[
    {key:'new',label:'Create campaign',type:'Action',Icon:Plus,action:onCreate},
    ...flat.map(([id,title,Icon])=>({key:id,label:names[id]||title,detail:names[id]?title:'',type:'Navigate',Icon:icons[id]||Icon,action:()=>go('/'+id)})),
    ...campaigns.map(c=>({key:c.id,label:c.name,detail:c.id+' '+c.brand,type:'Campaign',action:()=>go('/campaigns/'+c.id)})),
    ...accounts.map(a=>({key:a.id,label:a.name,detail:a.handle+' '+a.market,type:'Account',action:()=>onAccount(a.id)})),
    ...assets.map(a=>({key:a.id,label:a.name,detail:a.media_type,type:'Asset',action:()=>onAsset(a.id)}))
  ];
  const matches=options.filter(item=>[item.label,item.detail,item.type].join(' ').toLowerCase().includes(query.toLowerCase())).slice(0,12);
  useEffect(()=>{document.querySelector('.palette-results .focus')?.scrollIntoView({block:'nearest'});},[active]);
  const select=item=>{if(!item)return;onClose();item.action();};
  return <div className="overlay palette-wrap" onMouseDown={e=>e.currentTarget===e.target&&onClose()}><div className="palette" ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label="Command palette">
    <div className="command-input"><Search size={20}/><input autoFocus value={query} onChange={e=>{setQuery(e.target.value);setActive(0);}} placeholder="Search campaigns, accounts, assets…" aria-label="Command search" onKeyDown={e=>{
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
const primaryPages=['campaigns','creative','engagement','approvals','analytics'];
const secondaryPages=['integrations','settings'];
const names={creative:'Media library',studio:'Content studio',network:'Accounts',execution:'Execution monitor',audiences:'Audience insights'};
const icons={campaigns:Workflow,creative:Images,engagement:MessagesSquare,settings:SettingsIcon,integrations:Blocks};
function Sidebar({page,id,theme,setTheme,status,open,close,profile,showProfile,starred,collapse,collapsed,showPalette}){
  const campaigns=status?.campaigns||[];
  const favorites=campaigns.filter(c=>starred.includes(c.id));
  const recent=[...campaigns].sort((a,b)=>b.updated.localeCompare(a.updated)).filter(c=>!starred.includes(c.id)).slice(0,3);
  const item=key=>{
    const [,label,DefaultIcon]=flat.find(([k])=>k===key);
    const Icon=icons[key]||DefaultIcon;
    const text=names[key]||label;
    return <a href={'#/'+key} key={key} className={key===page?'current':''} aria-current={key===page?'page':undefined} aria-label={text} title={text} onClick={close}>
      <Icon size={18}/><span>{text}</span>{key==='approvals'&&status?.pending>0&&<small className="nav-counter">{status.pending}</small>}
    </a>;
  };
  const shortcuts=(title,links)=>links.length>0&&<section className="shortcuts">
    <h2>{title}</h2>
    {links.map(c=><a key={c.id} href={'#/campaigns/'+c.id} title={c.name} className={id===c.id?'current':''} onClick={close}><i className={campaignColor(c.id)}/><span>{c.name}</span></a>)}
  </section>;
  return <aside className={'sidebar '+(open?'mobile-open':'')}>
    <div className="side-brand"><a className="wordmark" href="#/campaigns" aria-label="Relay home" onClick={close}><Logo size={30}/><span>Relay</span></a>
      <button className="icon-btn side-collapse" aria-label={collapsed?'Expand sidebar':'Collapse sidebar'} onClick={collapse}>{collapsed?<PanelLeftOpen size={17}/>:<PanelLeftClose size={17}/>}</button>
      <button className="icon-btn mobile-close" aria-label="Close navigation" onClick={close}><X size={18}/></button>
    </div>
    <nav className="nav" aria-label="Workspace navigation">
      <button className="global-search" onClick={showPalette} aria-label="Quick search"><Search size={16}/><span>Search</span><kbd>{navigator.platform.includes('Mac')?'⌘ K':'Ctrl K'}</kbd></button>
      <div className="nav-group">
        <h2>Workspace</h2>
        {primaryPages.map(item)}
        <details className="nav-more" key={page} open={!primaryPages.includes(page)&&!secondaryPages.includes(page)}>
          <summary title="More tools" onClick={e=>{if(collapsed&&!open){e.preventDefault();collapse();e.currentTarget.parentNode.open=true;}}}><Ellipsis size={18}/><span>More tools</span><ChevronDown size={15}/></summary>
          {flat.filter(([key])=>![...primaryPages,...secondaryPages].includes(key)).map(([key])=>item(key))}
        </details>
      </div>
      {shortcuts('Starred',favorites)}
      {shortcuts('Recently updated',recent)}
      <div className="nav-bottom">{secondaryPages.map(item)}</div>
    </nav>
    <div className="sidebar-footer">
      <button className="profile-trigger" onClick={()=>{close();showProfile();}} title="Workspace operator"><span className="avatar">OP</span><span><b>Operator</b><small>{profile?.demo?'Demo workspace':'Private workspace'}</small></span></button>
      <button className="icon-btn" onClick={()=>setTheme(theme==='dark'?'light':'dark')} aria-label={theme==='dark'?'Switch to light theme':'Switch to dark theme'}>{theme==='dark'?<Sun size={17}/>:<Moon size={17}/>}</button>
    </div>
  </aside>;
}

function TopBar({env,setEnv,status,setMobile,label,page,id,notify,showPalette,collapsed,collapse}){
  const health=!status?'Connecting':status.emergency?'Publishing stopped':status.worker_paused?'Worker paused':status.worker_online?'Worker online':!status.heartbeat?'Connecting':'Worker offline';
  return <header className="topbar">
    <div className="breadcrumb">
      <button className="icon-btn mobile-menu" aria-label="Open navigation" onClick={()=>setMobile(true)}><Menu size={21}/></button>
      {collapsed&&<button className="icon-btn desktop-expand" aria-label="Expand sidebar" onClick={collapse}><PanelLeftOpen size={17}/></button>}
      <Layers3 className="crumb-home" size={16}/><span className="crumb-home">Workspace</span><ChevronRight className="crumb-home" size={14}/>
      <a href={'#/'+page}>{names[page]||label}</a>
      {page==='campaigns'&&id&&<><ChevronRight size={14}/><strong>{id}</strong></>}
    </div>
    <div className="top-actions">
      <button className="icon-btn mobile-search" onClick={showPalette} aria-label="Find anything"><Search size={18}/></button>
      <a className={'health '+(health==='Worker online'?'ok':'')} href="#/settings" title={health}><i/>{health}</a>
      <label className={'environment-switch '+env}><FlaskConical size={15}/><select aria-label="Workspace environment" value={env} onChange={e=>setEnv(e.target.value)}><option value="simulation">Simulation</option><option value="live">Live</option></select><ChevronDown size={13}/></label>
      <button className="icon-btn notification" type="button" aria-label="Notifications" onClick={notify}><Bell size={18}/>{status?.pending>0&&<i/>}</button>
    </div>
  </header>;
}
function SignIn({onSignIn}){
  const [password,set]=useState(''),[error,setError]=useState('');
  return <div className="login"><form className="panel form-grid" onSubmit={async e=>{e.preventDefault();try{await api('/session','POST',{password});onSignIn();}catch(err){setError(err.message);}}}><a className="wordmark" href="#/campaigns"><Logo/><span>RELAY</span></a><h1>Open your workspace</h1><Field label="Workspace password"><input autoFocus required type="password" value={password} onChange={e=>set(e.target.value)}/></Field>{error&&<div className="form-error">{error}</div>}<Button type="submit" tone="primary">Sign in</Button></form></div>;
}
function App(){
  const [page,id,tab]=useRoute(),[env,setEnvRaw]=useState(()=>localStorage.getItem('relay-env')||import.meta.env.VITE_RELAY_ENV||'simulation'),[theme,setThemeRaw]=useState(()=>localStorage.getItem('relay-theme')||'light');
  const [refresh,bump]=useState(0),[dialog,setDialog]=useState(null),[drawer,setDrawer]=useState(null),[palette,setPalette]=useState(false),[notice,setNotice]=useState(null),[days,setDays]=useState(30),[mobile,setMobile]=useState(false);
  const timeout=useRef();
  const [sessionRefresh,setSessionRefresh]=useState(0);
  const session=useData('/session',sessionRefresh);
  const {data:status,error:statusError}=useData(session.data?.authenticated?url('/analytics/overview',env):null,refresh,3000);
  const editor=page==='campaigns'&&!!id;
  const [compact,setCompact]=useState(()=>localStorage.getItem('relay-compact')==='true');
  const [wideEditor,setWideEditor]=useState(false);
  const collapsed=editor?!wideEditor:compact;
  function collapse(){
    if(editor)setWideEditor(!wideEditor);
    else {localStorage.setItem('relay-compact',String(!compact));setCompact(!compact);}
  }
  const [stars,setStars]=useState(()=>{
    try{return JSON.parse(localStorage.getItem('relay-stars'))||{};}catch{return {};}
  });
  const starred=stars[env]||[];
  function toggleStar(cid){
    const next={...stars,[env]:starred.includes(cid)?starred.filter(k=>k!==cid):[...starred,cid]};
    localStorage.setItem('relay-stars',JSON.stringify(next));
    setStars(next);
  }
  const showPalette=()=>{setMobile(false);setPalette(true);};
  const invalidate=useCallback(()=>bump(i=>i+1),[]);
  const toast=useCallback((text,error=false)=>{clearTimeout(timeout.current);setNotice({text,error});timeout.current=setTimeout(()=>setNotice(null),4200);},[]);
  const setEnv=value=>{if(page==="campaigns"&&id)go("/campaigns");setEnvRaw(value);localStorage.setItem('relay-env',value);setDialog(null);setDrawer(null);};
  const setTheme=value=>{setThemeRaw(value);localStorage.setItem('relay-theme',value);};
  useEffect(()=>{document.documentElement.dataset.theme=theme;},[theme]);
  useEffect(()=>{
    const keys=e=>{
      if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'&&!document.querySelector('.dialog,.drawer')){e.preventDefault();setPalette(p=>!p);}
      if(e.key==='Escape'&&!document.querySelector('.dialog,.palette')){setMobile(false);setDrawer(null);}
    };
    window.addEventListener('keydown',keys);
    return()=>window.removeEventListener('keydown',keys);
  },[]);
  const onCreate=()=>setDialog({kind:'new'}), onEdit=cp=>setDialog({kind:'create',cp}), onAsset=id=>setDrawer({kind:'asset',id}), onJob=id=>setDrawer({kind:'job',id}), onAccount=id=>setDrawer({kind:'account',id}), onDraft=id=>setDrawer({kind:'draft',id});
  if(!session.data)return <Load error={session.error}/>;
  if(!session.data.authenticated)return <SignIn onSignIn={()=>setSessionRefresh(i=>i+1)}/>;
  const nav=flat.find(([k])=>k===page)||flat[0],[,label]=nav;
  const shared={env,starred,toggleStar,refresh,invalidate,toast,onCreate,onEdit,onJob,onAsset,onAccount,onDraft};
  let content;
  switch(page){
    case 'campaigns':content=id?<CampaignDetail key={id} cid={id} tab={tab} {...shared}/>:<Campaigns {...shared} status={status} statusError={statusError}/>;break;
    case 'network':content=<Network key={id||'network'} subroute={id} {...shared}/>;break;
    case 'creative':content=<Creative {...shared}/>;break;
    case 'studio':content=<Studio {...shared}/>;break;
    case 'engagement':content=<Engagement {...shared}/>;break;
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
  return <div className={'layout'+(collapsed?' compact-nav':'')+(editor?' editing':'')}>
    {mobile&&<div className="mobile-scrim" onClick={()=>setMobile(false)}/>}
    <Sidebar page={nav[0]} {...{id,theme,setTheme,status,starred,collapse,collapsed,showPalette}} open={mobile} close={()=>setMobile(false)} profile={session.data} showProfile={()=>setDialog({kind:'profile'})}/>
    <main className="main">
      <TopBar {...{env,setEnv,status,setMobile,label,page,id,showPalette,collapsed,collapse}} notify={()=>setDialog({kind:'notifications'})}/>
      <div className="main-content" key={env}>{content}</div></main>
    {dialog?.kind==='new'&&<Modal title="New campaign" description={env==='live'?'Live Instagram':'Simulation'} onClose={()=>setDialog(null)}><NewWorkspace env={env} onAdvanced={()=>setDialog({kind:'create'})} onDone={cid=>{setDialog(null);invalidate();go('/campaigns/'+cid);}}/></Modal>}
    {dialog?.kind==='create'&&<Modal wide title={dialog.cp?'Edit campaign':'New campaign'} description={env==='simulation'?'Simulation environment':'Live Instagram environment'} onClose={()=>setDialog(null)}><Builder env={env} existing={dialog.cp} onClose={()=>setDialog(null)} onDone={cid=>{setDialog(null);invalidate();go('/campaigns/'+cid);toast(dialog.cp?'Campaign updated.':'Campaign saved.');}}/></Modal>}
    {dialog?.kind==='notifications'&&<Modal title="Workspace notifications" onClose={()=>setDialog(null)}><EventList events={status?.events||[]} limit={6} onSelect={e=>{setDialog(null);if(e.job_id)onJob(e.job_id);else go(e.campaign_id?'/campaigns/'+e.campaign_id+'/Activity':'/execution');}}/></Modal>}
    {dialog?.kind==='profile'&&<Modal title="Workspace operator" description={session.data.demo?'Local demonstration user':'Password-protected workspace'} onClose={()=>setDialog(null)}><div className="dialog-body stack"><p>Relay Studio · {env==='simulation'?'Simulation environment':'Live Instagram environment'}</p><Button onClick={()=>{setDialog(null);go('/settings');}}>Workspace settings</Button></div></Modal>}
    {drawer?.kind==='asset'&&<AssetInspector key={drawer.id} {...inspectorProps}/>}
    {drawer?.kind==='job'&&<JobInspector key={drawer.id} {...inspectorProps}/>}
    {drawer?.kind==='account'&&<AccountInspector key={drawer.id} {...inspectorProps}/>}
    {drawer?.kind==='draft'&&<DraftInspector key={drawer.id} {...inspectorProps}/>}
    {palette&&<Palette env={env} onClose={()=>setPalette(false)} onCreate={onCreate} onAsset={onAsset} onAccount={onAccount}/>}
    {notice&&<div className={'toast '+(notice.error?'error':'')} role={notice.error?'alert':'status'}>{notice.error?<CircleAlert size={18}/>:<Check size={18}/>}<span>{notice.text}</span><button className="icon-btn" onClick={()=>setNotice(null)} aria-label="Dismiss notification"><X size={16}/></button></div>}
  </div>;
}

createRoot(document.getElementById('root')).render(<App/>);
