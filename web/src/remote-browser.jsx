import React, {useEffect, useRef, useState} from 'react';
import {createPortal} from 'react-dom';
import {Monitor, Maximize, Minimize, ShieldCheck, X, ArrowLeft, ArrowRight, RotateCw, Globe, ChevronDown} from 'lucide-react';
import {API, api, Button, Panel} from './common.jsx';
import './remote-browser.css';

function Navigation({send,live,info}){
  const [value,edit]=useState('');
  const [error,warn]=useState('');
  useEffect(()=>{if(info.url)edit(info.url)},[info.url]);
  function go(e){
    e.preventDefault();
    const raw=value.trim();
    try{
      const url=new URL(raw.includes('://')?raw:'https://'+raw);
      if(url.protocol!=='https:'||url.username||url.password||url.port||url.href.length>3800)throw Error();
      send('go',url.href);warn('');
    }catch{warn('Enter a public HTTPS address without credentials or a custom port.')}
  }
  return <>
    <form className="viewer-nav" onSubmit={go}>
      {[[ArrowLeft,'Back','back'],[ArrowRight,'Forward','forward'],[RotateCw,'Reload','reload']].map(([Icon,label,key])=>
        <button key={key} type="button" className="icon-btn" aria-label={label} title={label} disabled={!live} onClick={()=>{warn('');send(key)}}><Icon size={16}/></button>)}
      <label><Globe size={15}/><input type="text" inputMode="url" autoCapitalize="none" autoComplete="off" spellCheck={false} value={value} aria-label="Website address" placeholder="Enter a public HTTPS address" onChange={e=>{edit(e.target.value);warn('')}}/></label>
      <Button type="submit" tone="primary" disabled={!live||!value.trim()}>Go</Button>
    </form>
    {error&&<div className="viewer-warning" role="alert">{error}</div>}
  </>
}

function Diagnostics({info}){
  const [open,toggle]=useState(true);
  const code=info.status;
  const result=info.error||(code===429?'Rate limited':code===403?'Access denied':code?'HTTP '+code:info.url?'Connecting…':'Ready to test');
  return <section className="viewer-net">
    <button type="button" aria-expanded={open} onClick={()=>toggle(!open)}>
      <span>Network diagnostics</span>
      <strong role="status" className={info.error||code>=400?'warn':code?'good':''}>{result}</strong>
      <ChevronDown size={16} style={{transform:open?'rotate(180deg)':'none'}}/>
    </button>
    {open&&<dl>{[['DNS',info.dns],['HTTPS',info.tls],['HTTP response',info.chain?.join(' → ')],
       ['Restrictions',info.error?.startsWith('Relay blocked')?'Blocked':info.restricted?info.restricted+' blocked':info.url?'None observed':null],
       ['Retry-After',info.retry||(code===429?'Not provided':null)]].map(([label,value])=>
        <div key={label}><dt>{label}</dt><dd>{value||'—'}</dd></div>)}</dl>}
  </section>
}

function Viewer({mode,close,refresh}){
  const dialog=useRef(null),screen=useRef(null);
  const [phase,setPhase]=useState('Starting browser…');
  const [message,setMessage]=useState('');
  const [expanded,expand]=useState(false);
  const [info,setInfo]=useState({});
  const socket=useRef(null);
  const send=(action,url)=>{if(socket.current?.readyState===WebSocket.OPEN)socket.current.send(JSON.stringify({action,url}));};
  const preview=mode==='preview';
  useEffect(()=>{
    let alive=true,ws,rfb,ended=false;
    const frame=dialog.current;
    frame.showModal();
    const finish=(detail,success=false)=>{
      if(!alive||ended)return;
      ended=true;
      setPhase(success?'Connected':'Session ended');
      setMessage(detail);
      ws?.close();
      refresh();
    };
    async function open(){
      const {default:RFB}=await import('@novnc/novnc');
      if(!alive)return;
      const {ticket}=await api('/desktop','POST',{mode});
      if(!alive)return;
      const url=new URL(API+'/desktop/stream',location.href);
      url.protocol='wss:';
      ws=new WebSocket(url);
      ws.binaryType='arraybuffer';
      ws.onopen=()=>ws.send(ticket);
      ws.addEventListener('close',e=>{
        if(e.reason.startsWith('Relay connected @'))finish(e.reason,true);
        else finish(preview?'Preview closed.':'The remote browser closed. Check the account list for confirmation.');
      });
      ws.onmessage=e=>{
        try{
          const {password,error}=JSON.parse(e.data);
          if(error)return finish(error);
          if(!password||!alive)return ws.close();
          ws.onmessage=null;
          socket.current=ws;
          if(preview)ws.addEventListener('message',event=>{
            if(typeof event.data!=='string')return;
            event.stopImmediatePropagation();
            if(alive)setInfo(JSON.parse(event.data));
          },true);
          rfb=new RFB(screen.current,ws,{credentials:{password}});
          rfb.scaleViewport=true;
          rfb.resizeSession=false;
          rfb.focusOnClick=true;
          rfb.addEventListener('connect',()=>{if(alive)setPhase('Live');});
          rfb.addEventListener('securityfailure',()=>finish('The display could not be authenticated.'));
          ws.send('ready');
        }catch{finish('Could not start the secure viewer. Close it and try again.');}
      };
    }
    open().catch(e=>finish(e.message));
    return ()=>{alive=false;rfb?.disconnect();ws?.close();frame.close();};
  },[mode,refresh]);
  return createPortal(<dialog aria-label="Remote browser" className={'remote-viewer'+(expanded?' expanded':'')} ref={dialog} onCancel={e=>{e.preventDefault();close();}}>
    <header>
      <Monitor size={20}/>
      <h2>{preview?'Test controls':'Instagram sign-in'}</h2>
      <span className={'viewer-status '+(phase==='Live'?'online':'')} role="status">{phase}</span>
      <button className="icon-btn" aria-label={expanded?'Restore size':'Expand viewer'} onClick={()=>expand(v=>!v)}>{expanded?<Minimize size={18}/>:<Maximize size={18}/>}</button>
      <button className="icon-btn" aria-label="Close browser" onClick={close}><X size={19}/></button>
    </header>
    {preview&&!message&&<Navigation send={send} live={phase==='Live'} info={info}/>}
    <div className="viewer-surface">
      <div ref={screen} className="viewer-screen" />
      {(message||phase!=='Live')&&<div className="viewer-notice"><p>{message||'Preparing a private display on Railway…'}</p>{message&&<Button onClick={close}>Close</Button>}</div>}
    </div>
    {preview&&!message&&<Diagnostics info={info}/>}
    <footer><ShieldCheck size={17}/><span>{preview?'Temporary browser · Use public pages only. Do not enter passwords.':'Sign in directly with Instagram. Wait for confirmation before closing.'}</span><small>{preview?'5 min idle limit':'5 min idle limit'}</small></footer>
  </dialog>,document.body);
}

export default function RemoteBrowser({refresh}){
  const [mode,setMode]=useState('');
  return <Panel title="Remote browser" subtitle="Private session on Railway" action={<Monitor size={19}/>}>
    <div className="panel-body stack">
      <p>Open Instagram here and complete sign-in yourself. Relay saves the confirmed browser session on Railway.</p>
      <div className="inline"><Button tone="primary" icon={Monitor} onClick={()=>setMode('signin')}>Open browser</Button>
        <Button onClick={()=>setMode('preview')}>Test controls</Button></div>
      <p className="muted">Test controls opens a temporary browser for public HTTPS pages and network diagnostics. Sessions close after 15 minutes or 5 idle minutes.</p>
    </div>
    {mode&&<Viewer mode={mode} close={()=>setMode('')} refresh={refresh}/>}
  </Panel>;
}

export function Browserless({refresh}){
  const dialog=useRef(null),active=useRef(null);
  const [view,setView]=useState(null);
  const [expanded,expand]=useState(false);
  const status=(token,close=false)=>api('/browserless/status','POST',{token,close});
  function release(){
    const job=active.current;
    active.current=null;
    clearTimeout(job?.timer);
    if(job?.token)status(job.token,true).catch(()=>{});
  }
  useEffect(()=>()=>release(),[]);
  function close(){
    release();
    dialog.current.close();
    setView(null);
  }
  async function start(mode){
    const job={};
    active.current=job;
    setView({mode,state:'starting'});
    dialog.current.showModal();
    try{
      const {token}=await api('/browserless','POST',{mode});
      job.token=token;
      if(active.current!==job)return await status(token,true);
      async function poll(){
        try{
          const result=await status(token);
          if(active.current!==job)return;
          setView({...result,mode});
          if(result.state==='connected')refresh();
          else if(['starting','live','confirming'].includes(result.state))job.timer=setTimeout(poll,1500);
        }catch(e){
          if(active.current===job){release();setView({mode,error:e.message});}
        }
      }
      await poll();
    }catch(e){if(active.current===job)setView({mode,error:e.message});}
  }
  const messages={starting:'Opening Browserless…',confirming:'Confirming your Instagram account…',
    connected:'Connected @'+view?.handle,ended:'Session ended. Open a new browser to try again.'};
  return <Panel title="Remote browser" subtitle="Browserless Cloud" action={<Monitor size={19}/>}>
    <div className="panel-body stack">
      <p>Sign in to Instagram in a hosted browser. Relay saves encrypted session cookies for this account.</p>
      <div className="inline"><Button tone="primary" icon={Monitor} onClick={()=>start('signin')}>Open browser</Button>
        <Button onClick={()=>start('preview')}>Test controls</Button></div>
      <p className="muted">You have up to 90 seconds to sign in. Have your verification code ready. Test controls opens a temporary keyboard and mouse test.</p>
    </div>
    {createPortal(<dialog ref={dialog} aria-label="Browserless" className={'remote-viewer'+(expanded?' expanded':'')} onCancel={e=>{e.preventDefault();close();}}>
      <header><Monitor size={20}/><h2>{view?.mode==='preview'?'Test controls':'Instagram sign-in'}</h2>
        <button className="icon-btn" aria-label="Toggle size" onClick={()=>expand(v=>!v)}>{expanded?<Minimize/>:<Maximize/>}</button>
        <button className="icon-btn" aria-label="Close browser" onClick={close}><X/></button></header>
      <div className="viewer-surface">
        {view?.url?<iframe title="Browserless live browser" referrerPolicy="no-referrer" style={{width:'100%',height:'100%',border:0}} src={view.url}/>:
          <div className="viewer-notice" role="status">{view?.error||messages[view?.state]}</div>}
      </div>
      <footer>{view?.mode==='preview'?'Use test text only.':'Wait for account confirmation before closing.'}</footer>
    </dialog>,document.body)}
  </Panel>;
}
