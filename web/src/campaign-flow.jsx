import React,{useEffect,useRef,useState} from 'react';
import {Background,Handle,Position,ReactFlow,useNodesState,useReactFlow,useViewport} from '@xyflow/react';
import {ArrowRight,CalendarClock,ChevronDown,ChevronLeft,ChevronRight,Expand,GitFork,Instagram,Maximize,MessageCircle,Minimize,Minus,Play,Plus,Radio,RotateCcw,Search,Sparkles,Workflow,X} from 'lucide-react';
import {API,Badge,Button,go,statusTone} from './common.jsx';
import '@xyflow/react/dist/style.css';
import './campaign-flow.css';

const fit={padding:{top:74,bottom:28,x:'5%'},maxZoom:1.1,minZoom:0.65};
const symbols={campaign:Radio,distribution:GitFork,writer:Sparkles,post:Instagram,comment:MessageCircle};
const timeFormat=new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'});
const time=iso=>iso?timeFormat.format(new Date(iso)):'Unscheduled';
const failed=new Set(['Failed','Blocked','Unknown outcome']);
const done=new Set(['Sent','Skipped','Verified','Cancelled']);
const awaiting=new Set(['Draft','Review media','Pending','Proposed']);
const filters={
  'All posts':()=>true,
  'Needs attention':p=>[p,...p.comments].some(i=>failed.has(i.status)||awaiting.has(i.status)),
  Upcoming:p=>[p,...p.comments].some(i=>!failed.has(i.status)&&!awaiting.has(i.status)&&!done.has(i.status)),
  Published:p=>p.status==='Verified',
  'With comments':p=>p.comments.length>0,
};

function priority(post){
  const branch=[post,...post.comments];
  if(branch.some(i=>failed.has(i.status)))return 0;
  if(branch.some(i=>awaiting.has(i.status)))return 1;
  if(branch.some(i=>!done.has(i.status)))return 2;
  return 3;
}

function useCompact(){
  const [compact,set]=useState(()=>window.innerWidth<=760);
  useEffect(()=>{
    const media=window.matchMedia('(max-width:760px)');
    const update=()=>set(media.matches);
    media.addEventListener('change',update);
    return ()=>media.removeEventListener('change',update);
  },[]);
  return compact;
}

function Step({data}){
  const {kind,label,title,detail,status,item,add,visit,review,run,canMove,compact}=data;
  const Icon=symbols[kind];
  return <div className={'flow-step flow-'+kind}>
    {kind!=='campaign'&&<Handle type="target" position={compact?Position.Top:Position.Left} isConnectable={!!canMove} isConnectableStart={false}/>}
    <button className="flow-body" onClick={visit} title={detail||title}>
      <span className="flow-header">
        <span className="flow-symbol"><Icon size={19}/></span>
        <span className="flow-title"><small>{label}</small><strong>{title}</strong></span>
      </span>
      <span className="flow-content">
        {item?.media_type?.startsWith('image/')&&<img alt="" draggable={false} src={API+'/assets/'+item.asset_id+'/file'}/>}
        <span className="flow-detail">{detail}</span>
      </span>
      {item&&<span className="flow-when"><CalendarClock size={14}/>{time(item.time)}</span>}
      {data.progress!=null&&<span className="node-track"><i style={{width:data.progress+'%'}}/></span>}
    </button>
    {(status||data.link)&&<div className="node-foot">
      {status&&<Badge>{review?'Draft':status}</Badge>}
      {data.link&&<button className="node-link nodrag" onClick={visit}>{data.link}<ArrowRight size={13}/></button>}
      {run&&<button className="node-link nodrag" title="Make this simulated post and its approved comments due now" onClick={run}><Play size={12}/>Run now</button>}
      {review&&<button className="node-link nodrag" onClick={review}>Review media</button>}
    </div>}
    {add&&<button className="flow-add nodrag" title={add.title} aria-label={add.title} onClick={add.run}><Plus size={14}/></button>}
    {kind!=='comment'&&<Handle type="source" position={compact?Position.Bottom:Position.Right} isConnectable={!!add} isConnectableEnd={false}/>}
  </div>;
}
const nodeTypes={step:Step};

function graph({cp,editable,active,inspect,open,onAsset,advance,canReply},posts,compact){
  const nodes=[],edges=[];
  const route=tab=>()=>go('/campaigns/'+cp.id+'/'+tab);
  const gap=215;
  function node(id,column,center,data){
    const height=data.item?180:data.kind==='campaign'?150:145;
    const position=compact?{x:0,y:[0,194,385,618+center][column]}:{x:[0,327,657,990][column],y:center-height/2};
    nodes.push({id,type:'step',position,data:{...data,compact},ariaLabel:data.label+' '+data.title});
  }
  function connect(source,target,tone='violet'){
    edges.push({id:source+'>'+target,source,target,className:'edge-'+tone,selectable:false});
  }
  const postAction=editable?{title:'Add post to campaign',run:()=>open({kind:'post'})}:null;
  const writer=cp.story.agents.find(a=>a.kind==='post');
  const groups=new Map();
  for(const p of posts){
    const key=p.agent?'writer':p.post_id?'manual':'distribution';
    if(!groups.has(key))groups.set(key,[]);
    groups.get(key).push(p);
  }
  if(!posts.length)groups.set('writer',[]);
  let y=0;
  for(const [key,items] of groups){
    const start=y;
    for(const post of items){
      const runnable=cp.environment==='simulation'&&active&&cp.state!=='Paused'&&post.job&&(
        ['Scheduled','Queued','Retry scheduled'].includes(post.status)||
        (post.status==='Verified'&&post.comments.some(c=>c.approved&&!c.item_id)));
      const add=canReply(post)?{title:'Add comment to @'+post.handle,run:()=>open({kind:'comment',parent:post})}:null;
      const height=Math.max(1,post.comments.length)*gap;
      node(post.id,2,y+(height-gap)/2,{kind:'post',label:'Instagram post',title:'@'+post.handle,
        detail:post.caption||post.asset||'Add media',item:post,status:post.status,run:runnable?()=>advance(post):null,visit:()=>inspect(post),add,
        review:post.media_status==='Draft'?()=>onAsset(post.asset_id):null});
      connect(key,post.id,statusTone(post.status));
      post.comments.forEach((comment,i)=>{
        node(comment.id,3,y+i*gap,{kind:'comment',label:comment.agent?'Comment writer':comment.kind,
          title:'@'+comment.handle,detail:comment.message||comment.comment_text,item:comment,status:comment.status,
          canMove:active&&comment.approved!=null&&!comment.item_id,visit:()=>inspect(comment)});
        connect(post.id,comment.id,statusTone(comment.status));
      });
      y+=height;
    }
    if(!items.length)y+=gap;
    const middle=(start+y-gap)/2;
    if(key==='writer'){
      node(key,1,middle,{kind:'writer',label:'Agent',title:writer?'Post writer':'Run writers',
        detail:writer?.instructions||'Draft a post and an optional follow-up.',visit:editable?()=>open({kind:'post',generate:true}):route('Agents'),
        link:editable?'Draft with writer':'Writer settings',
        add:editable?{title:'Generate post draft',run:()=>open({kind:'post',generate:true})}:null});
    }else{
      const manual=key==='manual';
      const count=cp.jobs.filter(j=>j.state==='Verified').length;
      node(key,1,middle,{kind:'distribution',label:manual?'Storyboard':'Campaign plan',
        title:manual?'Post schedule':'Distribution',detail:manual?'Dates and times for each post':cp.jobs.length?count+' of '+cp.jobs.length+' published':cp.assignments.length+' proposed publications',
        progress:!manual&&cp.jobs.length?100*count/cp.jobs.length:null,
        link:manual?'View timeline':'View assignments',visit:route(manual?'Timeline':'Distribution')});
    }
    connect('campaign',key);
  }
  node('campaign',0,(y-gap)/2,{kind:'campaign',label:'Campaign',title:cp.name,detail:cp.brief,status:cp.state,
    link:'Brief',visit:route('Overview'),add:postAction});
  return {nodes,edges};
}

function Tools({reset,expanded,expand}){
  const flow=useReactFlow();
  const {zoom}=useViewport();
  return <div className="flow-controls">
    <button aria-label="Zoom out" title="Zoom out" onClick={()=>flow.zoomOut()}><Minus size={16}/></button>
    <button aria-label="Actual size" title="Actual size" onClick={()=>flow.zoomTo(1)}>{Math.round(zoom*100)}%</button>
    <button aria-label="Zoom in" title="Zoom in" onClick={()=>flow.zoomIn()}><Plus size={16}/></button>
    <i/>
    <button aria-label="Fit to screen" title="Fit to screen" onClick={()=>flow.fitView({padding:'6%',maxZoom:1.15})}><Maximize size={16}/></button>
    <button aria-label="Auto layout" title="Reset node positions" onClick={reset}><RotateCcw size={16}/></button>
    <button aria-label={expanded?'Exit full screen':'Full screen'} title={expanded?'Exit full screen':'Full screen'} onClick={()=>expand(!expanded)}>{expanded?<Minimize size={16}/>:<Expand size={16}/>}</button>
  </div>;
}

function Canvas({model,storageKey,open,expanded,expand,compact,highlight}){
  const [nodes,setNodes,onNodesChange]=useNodesState([]);
  const [flow,setFlow]=useState(null);
  const [layout,setLayout]=useState(()=>{
    try{return JSON.parse(localStorage.getItem(storageKey))||{};}catch{return {};}
  });
  const ids=model.nodes.map(n=>n.id).join(',');
  useEffect(()=>{
    setNodes(previous=>{
      const old=new Map(previous.map(n=>[n.id,n]));
      return model.nodes.map(n=>({...old.get(n.id),...n,position:old.get(n.id)?.dragging?old.get(n.id).position:layout[n.id]||n.position}));
    });
  },[model,layout,setNodes]);
  const stage=useRef(null);
  useEffect(()=>{
    if(!flow)return;
    let timer;
    const adjust=()=>{
      clearTimeout(timer);
      timer=setTimeout(()=>{
        if(!stage.current)return;
        const target=highlight?flow.getNode(highlight):null;
        if(compact){
          const zoom=Math.max(.73,Math.min(1,(stage.current.clientHeight-28)/575));
          const x=(stage.current.clientWidth-246*zoom)/2-(target?.position.x||0)*zoom;
          const y=target?Math.min(16,stage.current.clientHeight-(target.position.y+190)*zoom-14):16;
          flow.setViewport({x,y,zoom});
        }else if(target){
          flow.fitView(fit).then(()=>{
            if(!stage.current)return;
            const {x,y,zoom}=flow.getViewport();
            const left=x+target.position.x*zoom,top=y+target.position.y*zoom;
            if(left<0||top<65||left+246*zoom>stage.current.clientWidth||top+190*zoom>stage.current.clientHeight){
              flow.setCenter(target.position.x+123,target.position.y+90,{zoom:1});
            }
          });
        }else flow.fitView(fit);
      },65);
    };
    const observer=new ResizeObserver(adjust);
    observer.observe(stage.current);
    return ()=>{observer.disconnect();clearTimeout(timer);};
  },[flow,ids,expanded,compact,highlight]);
  function persist(next){
    setLayout(next);
    try{localStorage.setItem(storageKey,JSON.stringify(next));}catch{/* layout still works in memory */}
  }
  function reparent({source,target}){
    const parent=nodes.find(n=>n.id===source).data.item;
    const comment=nodes.find(n=>n.id===target).data.item;
    open({...comment,parent,approved:false});
  }
  return <div className="flow-stage" ref={stage}>
    <ReactFlow nodes={nodes} edges={model.edges} nodeTypes={nodeTypes} onNodesChange={onNodesChange}
      onInit={setFlow} minZoom={0.14} maxZoom={1.9} deleteKeyCode={null} nodesConnectable
      onNodeDragStop={(_,node,moved)=>persist({...layout,...Object.fromEntries((moved.length?moved:[node]).map(n=>[n.id,n.position]))})}
      isValidConnection={({source,target})=>{
        const from=nodes.find(n=>n.id===source)?.data,to=nodes.find(n=>n.id===target)?.data;
        return !!(from?.kind==='post'&&from.add&&to?.canMove&&to.item.parent?.id!==source);
      }}
      onConnect={reparent}
      onConnectEnd={(e,state)=>{
        if(state.toHandle||state.isValid||!state.fromNode)return;
        const point=e.changedTouches?.[0]||e;
        const hit=document.elementFromPoint(point.clientX,point.clientY);
        if(hit?.closest('.react-flow__pane')&&!hit.closest('.react-flow__node,button,input,select'))state.fromNode.data.add?.run();
      }}
      zoomOnDoubleClick={false} snapToGrid snapGrid={[10,10]}>
      <Background gap={20} size={1.15} color="var(--flow-dot)"/>
      <Tools {...{expand,expanded}} reset={()=>{persist({});setTimeout(()=>flow?.fitView(fit),80);}}/>
    </ReactFlow>
  </div>;
}

function Finder({matches,filter,setFilter,query,setQuery,locate}){
  const [show,setShow]=useState(false);
  const search=useRef(null);
  function keys(e){
    if(e.key==='Escape'){
      setShow(false);search.current.blur();e.stopPropagation();
    }else if(show&&['ArrowDown','ArrowUp'].includes(e.key)){
      const results=[...e.currentTarget.querySelectorAll('.finder-results button')];
      e.preventDefault();
      const index=results.indexOf(e.target)+(e.key==='ArrowDown'?1:-1);
      (results[index]||search.current).focus();
    }
  }
  return <div className="post-finder" onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget))setShow(false);}} onKeyDown={keys}>
    <div className="finder-input"><Search size={16}/>
      <input type="search" ref={search} placeholder="Find a post…" aria-label="Find a post" value={query}
        onFocus={()=>setShow(true)} onChange={e=>{setQuery(e.target.value);setShow(true);}}
        onKeyDown={e=>{if(e.key==='Enter'&&matches.length){setShow(false);locate(0);search.current.blur();}}}/>
      {query&&<button className="icon-btn" aria-label="Clear search" onClick={()=>setQuery('')}><X size={14}/></button>}
    </div>
    <label className="flow-filter">
      <select aria-label="Filter posts" value={filter} onFocus={()=>setShow(false)} onChange={e=>setFilter(e.target.value)}>
        {Object.keys(filters).map(f=><option key={f}>{f}</option>)}
      </select><ChevronDown size={14}/>
    </label>
    {show&&<div className="finder-results">
      <div>{matches.length} matching posts</div>
      {matches.map((item,i)=><button key={item.id} onClick={()=>{locate(i);setShow(false);}}>
        <span><strong>@{item.handle}</strong><small>{time(item.time)} · {item.caption||item.asset}</small></span>
        <Badge>{item.status}</Badge>
      </button>)}
    </div>}
  </div>;
}

export default function CampaignFlow(props){
  const {cp,posts,editable,open,canComment,focus,setFocus,canReply}=props;
  const compact=useCompact();
  const [short,setShort]=useState(()=>window.innerHeight<800);
  useEffect(()=>{
    const resize=()=>setShort(window.innerHeight<800);
    window.addEventListener('resize',resize);
    return ()=>window.removeEventListener('resize',resize);
  },[]);
  const size=compact?1:short?2:3;
  const [start,setStart]=useState(0),[query,setQuery]=useState(''),[filter,setFilter]=useState('All posts'),[expanded,expand]=useState(false);
  const [highlight,setHighlight]=useState('');
  useEffect(()=>{
    if(!expanded)return;
    const exit=e=>{if(e.key==='Escape'&&!document.querySelector('.overlay'))expand(false);};
    window.addEventListener('keydown',exit);
    return ()=>window.removeEventListener('keydown',exit);
  },[expanded]);
  // Keep a branch under the pointer when a background refresh changes its status.
  const [initialRanks]=useState(()=>new Map(posts.map(p=>[p.id,priority(p)])));
  const rank=p=>initialRanks.get(p.id)??priority(p);
  const ordered=posts.slice().sort((a,b)=>rank(a)-rank(b));
  useEffect(()=>{
    if(!focus)return;
    const target=ordered.findIndex(p=>p.id===focus||p.comments.some(c=>c.id===focus));
    if(target!==-1){setQuery('');setFilter('All posts');setStart(Math.floor(target/size)*size);setHighlight(focus);setFocus('');}
  },[focus,ordered,size,setFocus]);
  const matches=ordered.filter(p=>filters[filter](p)&&[p.handle,p.caption,p.asset,p.status,...p.comments.flatMap(c=>[c.handle,c.message])].join(' ').toLowerCase().includes(query.trim().replace(/^@/,'').toLowerCase()));
  const offset=Math.min(Math.floor(start/size),Math.max(0,Math.ceil(matches.length/size)-1))*size;
  const visible=matches.slice(offset,offset+size);
  const model=graph(props,visible,compact);
  for(const n of model.nodes)if(n.id===highlight)n.className='focused-branch';
  const layoutKey=['relay-flow-v2',cp.environment,cp.id,compact?'phone':'desktop',...visible.map(p=>p.id)].join(':');
  const parent=visible.find(canReply)||posts.find(canReply);
  const published=cp.jobs.filter(j=>j.state==='Verified').length;
  function clear(){setQuery('');setFilter('All posts');setStart(0);setHighlight('');}
  return <div className={'campaign-flow'+(expanded?' is-expanded':'')}>
    <div className="flow-bar">
      {posts.length>0?<Finder {...{matches,filter,query}} setFilter={value=>{setFilter(value);setStart(0);setHighlight('');}}
        setQuery={value=>{setQuery(value);setStart(0);setHighlight('');}}
        locate={index=>{setStart(index);setHighlight(matches[index].id);}}/>:
        <span className="flow-start">{editable?'Start with a post or let a writer draft one.':'No posts in this campaign.'}</span>}
      <div className="flow-actions">
        {(editable||canComment)&&<Button icon={Sparkles} onClick={()=>open({kind:editable?'post':'comment',parent:editable?null:parent,generate:true})}>{editable?'Run writers':'Draft comment'}</Button>}
        {canComment&&<Button icon={MessageCircle} onClick={()=>open({kind:'comment',parent})}>Add comment</Button>}
        {editable&&<Button icon={Plus} tone="primary" onClick={()=>open({kind:'post'})}>Add post</Button>}
      </div>
    </div>
    {!matches.length&&posts.length?<div className="empty">No matching posts. <Button onClick={clear}>Clear filters</Button></div>:
      <Canvas key={layoutKey} {...{model,open,expanded,expand,compact,highlight}} storageKey={layoutKey}/>}
    <footer>
      <button className="flow-stats" onClick={()=>go('/campaigns/'+cp.id+(cp.jobs.length?'/Execution':'/Timeline'))}>
        <Workflow size={16}/>{cp.jobs.length?published+' of '+cp.jobs.length+' jobs verified':posts.length+' post'+(posts.length===1?'':'s')+' · '+cp.story.comments.length+' comments'}
        <ArrowRight size={14}/>
      </button>
      <span className="flow-hint">{(editable||canComment)&&'Drag a port to add a draft · '}All times IST</span>
      <div className="flow-pages">
        <button className="icon-btn" aria-label="Previous posts" disabled={!offset} onClick={()=>setStart(offset-size)}><ChevronLeft size={17}/></button>
        <span aria-live="polite">{matches.length?(offset+1)+(visible.length>1?'–'+(offset+visible.length):'')+' of '+matches.length:'0 posts'}</span>
        <button className="icon-btn" aria-label="Next posts" disabled={offset+size>=matches.length} onClick={()=>setStart(offset+size)}><ChevronRight size={17}/></button>
      </div>
    </footer>
  </div>;
}
