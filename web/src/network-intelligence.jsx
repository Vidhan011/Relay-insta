import React, { useMemo, useState } from 'react';
import { applyNodeChanges, Background, Controls, ReactFlow } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { ArrowDownToLine, AudioLines, BookOpen, ChartNoAxesCombined, FlaskConical, GitFork, MessagesSquare, Pause, Play, Plus, Radio, Settings2, Users, Workflow } from 'lucide-react';
import { api, Badge, Button, Definition, Drawer, Empty, Field, Load, number, PageHead, Panel, SearchBox, url, useData } from './common.jsx';

const prefix='/intelligence';
const views=[
  ['Experiments',FlaskConical],['Agent Directory',Users],['Network Graph',GitFork],['Activity Stream',AudioLines],
  ['Conversations',MessagesSquare],['Shared Knowledge',BookOpen],['Performance Intelligence',ChartNoAxesCombined],['System Controls',Settings2],
];

function Metric({label,value}){
  return <div className="intel-metric"><span>{label}</span><strong>{typeof value==='number'?number(value):value}</strong></div>;
}

export default function NetworkIntelligence({env,refresh,invalidate,toast}){
  const [view,setView]=useState('Experiments'),[selection,select]=useState(''),[agent,inspect]=useState(null);
  const collection=useData(prefix+'/experiments',refresh,3500);
  const runs=collection.data?.items||[];
  const run=runs.find(item=>item.id===selection)||runs[0];
  const system=useData(prefix+'/system',refresh,5000);
  async function change(path,method,data){
    try{
      const result=await api(prefix+path,method,data);
      invalidate();
      if(result.error)toast(result.error,true);
      return result;
    }catch(error){toast(error.message,true);return null;}
  }
  const paths={env,run,refresh,change,inspect};
  return <div className="intel">
    <PageHead title="Network Intelligence" description="Coordinate account agents, inspect their decisions and run isolated editorial experiments."
      actions={<div className="intel-runtime"><span className={system.data?.worker&&Date.now()-Date.parse(system.data.worker)<180000&&!system.data.paused?'on':''}/>{system.data?.paused?'Orchestration paused':system.data?.worker&&Date.now()-Date.parse(system.data.worker)<180000?'Orchestration online':'Worker unavailable'}</div>}/>
    <nav className="intel-tabs" aria-label="Intelligence views">{views.map(([name,Icon])=><button type="button" key={name}
      aria-current={name===view?'page':undefined} onClick={()=>setView(name)}><Icon size={16}/>{name}</button>)}</nav>
    {view==='Experiments'&&<Lab {...paths} runs={runs} select={select} load={collection} modelDefaultBudget={system.data?.model_default_budget||0} modelMinimumBudget={system.data?.model_minimum_budget||9000}/>}
    {view==='Agent Directory'&&<Directory {...paths}/>}
    {view==='Network Graph'&&<Graph {...paths} runs={runs} select={select}/>}
    {view==='Activity Stream'&&<Activity {...paths} runs={runs} select={select}/>}
    {view==='Conversations'&&<Conversations {...paths} runs={runs} select={select}/>}
    {view==='Shared Knowledge'&&<Knowledge {...paths}/>}
    {view==='Performance Intelligence'&&<Performance {...paths}/>}
    {view==='System Controls'&&<System {...paths} state={system}/>}
    {agent&&<AgentInspector {...paths} target={agent} close={()=>inspect(null)}/>}
  </div>;
}

function Lab({run,runs,select,refresh,change,load,modelDefaultBudget,modelMinimumBudget}){
  const [name,setName]=useState(''),[count,setCount]=useState(10),[budget,setBudget]=useState(80);
  const [categories,setCategories]=useState(''),[tokenOverride,setTokens]=useState(null),[turns,setTurns]=useState(2);
  const [compare,setCompare]=useState(''),[busy,setBusy]=useState(false);
  const tokens=tokenOverride??modelDefaultBudget;
  const detail=useData(run?prefix+'/experiments/'+run.id:null,refresh,2000);
  const comparison=useData(compare?prefix+'/experiments/'+compare:null,refresh);
  async function create(event){
    event.preventDefault();
    setBusy(true);
    const result=await change('/experiments','POST',{name,count,budget,categories,token_budget:tokens,max_turns:turns});
    setBusy(false);
    if(result){select(result.id);setName('');}
  }
  async function control(action){
    await change('/experiments/'+run.id+'/control','POST',{action,actions:100,steps:1});
  }
  return <div className="intel-split">
    <Panel title="Experiment setup" subtitle="Isolated simulation" className="intel-side">
      <form className="intel-form" onSubmit={create}>
        <Field label="Experiment name"><input required maxLength="100" placeholder="e.g. Watch editorial lab" value={name} onChange={e=>setName(e.target.value)}/></Field>
        <div className="field"><span>Account agents</span><div className="intel-presets" role="group" aria-label="Account agents">{[5,10,25,100,250].map(value=><button type="button" key={value}
          aria-pressed={value===count} onClick={()=>{setCount(value);setBudget(value*8);}}>{value}</button>)}</div></div>
        <Field label="Editorial categories" help="Comma-separated. Leave blank for a mixed editorial team."><input value={categories} onChange={e=>setCategories(e.target.value)} maxLength="300" placeholder="watches, design, photography"/></Field>
        <div className="intel-form-row">
          <Field label="Action limit"><input required type="number" min={count} max="100000" value={budget} onChange={e=>setBudget(+e.target.value)}/></Field>
          <Field label="Reply turns"><input required type="number" min="0" max="6" value={turns} onChange={e=>setTurns(+e.target.value)}/></Field>
        </div>
        <Field label="Model token limit" help={`Zero uses rules only. Allow at least ${number(modelMinimumBudget)} tokens for source analysis.`}><input required type="number" min="0" max="1000000" value={tokens} onChange={e=>setTokens(+e.target.value)}/></Field>
        <Button type="submit" tone="primary" icon={Plus} disabled={busy}>Create experiment</Button>
      </form>
      {load.error&&<Empty text={load.error}/>}
      {runs.length>0&&<div className="intel-run-list">{runs.map(item=><button type="button" key={item.id} aria-pressed={run?.id===item.id} onClick={()=>select(item.id)}>
        <span>{item.name}<small>{item.agents} agents · {item.posts} publications</small></span><Badge>{item.state}</Badge></button>)}</div>}
    </Panel>
    <div className="intel-stack">
      {!run?<Panel><Empty icon={FlaskConical} title="Create an experiment" text="Choose a preset and add an original post to start testing the network."/></Panel>:
      !detail.data?<Load error={detail.error}/>:<>
        <Panel title={detail.data.name} className="intel-experiment" action={<Badge tone={detail.data.state==='running'?'green':'neutral'}>{detail.data.state}</Badge>}>
          <div className="intel-metrics"><Metric label="Agents" value={detail.data.members.length}/><Metric label="Actions" value={detail.data.used+' / '+detail.data.budget}/>
            <Metric label="Lab clock" value={detail.data.clock}/><Metric label="Memory entries" value={detail.data.memory}/></div>
          <div className="intel-actions">
            {detail.data.state==='running'?<Button icon={Pause} onClick={()=>control('pause')}>Pause</Button>:
              <Button icon={Play} tone="primary" disabled={detail.data.state==='budget'} onClick={()=>control(detail.data.used?'resume':'start')}>{detail.data.used?'Resume':'Start'}</Button>}
            <Button onClick={()=>control('advance')}>Advance clock</Button><Button onClick={()=>control('extend')}>Add 100 actions</Button>
            <a className="button" href={'/api/v1'+prefix+'/experiments/'+run.id+'/export'} download><ArrowDownToLine size={15}/>Export</a>
          </div>
          <div className="intel-lab-stats">{Object.entries(detail.data.queue).map(([state,total])=><span key={state}>{state} <b>{total}</b></span>)}
            {Object.entries(detail.data.interactions).map(([kind,total])=><span key={kind}>{kind} <b>{total}</b></span>)}
            <span>model token budget <b>{detail.data.tokens} / {detail.data.token_budget}</b></span>{detail.data.model_cost_usd!=null&&<span>estimated USD <b>{detail.data.model_cost_usd}</b></span>}
          </div>
        </Panel>
        <PostForm key={run.id} run={detail.data} change={change}/>
        {detail.data.posts.length>0&&<Panel title="Analysed publications" subtitle="Source evidence and model output">
          {detail.data.posts.map(post=><details className="intel-record" key={post.id}><summary>{post.title}<Badge>{post.analysis?.engine||'Queued'}</Badge></summary>
            <p>{post.caption}</p>{post.analysis&&<RunOutput output={post.analysis}/>}
          </details>)}
        </Panel>}
        {detail.data.posts.length>0&&<InteractionForm key={run.id} run={detail.data} change={change}/>}
        {runs.length>1&&<Panel title="Compare experiments">
          <div className="intel-body"><Field label="Compare against"><select value={compare} onChange={e=>setCompare(e.target.value)}>
            <option value="">Select a run</option>{runs.filter(other=>other.id!==run.id).map(other=><option value={other.id} key={other.id}>{other.name}</option>)}</select></Field>
          {comparison.data&&<Definition entries={[
            ['Actions',detail.data.used+' / '+comparison.data.used],['Memory entries',detail.data.memory+' / '+comparison.data.memory],
            ['Comments',(detail.data.interactions.comment||0)+' / '+(comparison.data.interactions.comment||0)],
            ['Replies',(detail.data.interactions.reply||0)+' / '+(comparison.data.interactions.reply||0)],['Model tokens',detail.data.tokens+' / '+comparison.data.tokens],
          ]}/>}</div>
        </Panel>}
      </>}
    </div>
  </div>;
}

function PostForm({run,change}){
  const [author,setAuthor]=useState(''),[title,setTitle]=useState(''),[caption,setCaption]=useState(''),[asset,setAsset]=useState('');
  const assets=useData('/assets').data||[];
  async function submit(event){
    event.preventDefault();
    const result=await change('/experiments/'+run.id+'/posts','POST',{agent_id:author||run.members[0]?.id,title,caption,asset_id:asset});
    if(result){setTitle('');setCaption('');}
  }
  return <Panel title="Introduce an original post" subtitle="Authors and interactions stay inside this experiment">
    <form className="intel-form" onSubmit={submit}>
      <div className="intel-form-row"><Field label="Post title"><input required maxLength="120" value={title} onChange={e=>setTitle(e.target.value)}/></Field>
        <Field label="Author"><select value={author} onChange={e=>setAuthor(e.target.value)}><option value="">First lab account</option>
          {run.members.map(member=><option value={member.id} key={member.id}>{member.name}</option>)}</select></Field></div>
      <Field label="Caption or source text"><textarea required rows="3" maxLength="4000" value={caption} onChange={e=>setCaption(e.target.value)}/></Field>
      <Field label="Creative attachment"><select value={asset} onChange={e=>setAsset(e.target.value)}><option value="">Text only</option>
        {assets.map(item=><option key={item.id} value={item.id}>{item.name} · {item.media_type}</option>)}</select></Field>
      <Button type="submit" icon={Plus} disabled={!run.members.length}>Add lab post</Button>
    </form>
  </Panel>;
}

function InteractionForm({run,change}){
  const [kind,setKind]=useState('like'),[author,setAuthor]=useState(''),[post,setPost]=useState(''),[message,setMessage]=useState('');
  return <Panel title="Add a simulated interaction"><form className="intel-form" onSubmit={async e=>{
    e.preventDefault();
    const result=await change('/experiments/'+run.id+'/interactions','POST',{
      agent_id:author||run.members[0]?.id,post_id:post||run.posts[0]?.id,kind,text:message
    });
    if(result)setMessage('');
  }}>
    <div className="intel-form-row"><Field label="Post"><select value={post} onChange={e=>setPost(e.target.value)}>
      <option value="">Most recent post</option>{run.posts.map(item=><option key={item.id} value={item.id}>{item.title}</option>)}</select></Field>
      <Field label="Account"><select value={author} onChange={e=>setAuthor(e.target.value)}><option value="">First lab account</option>
        {run.members.map(member=><option key={member.id} value={member.id}>{member.name}</option>)}</select></Field></div>
    <div className="intel-form-row"><Field label="Interaction"><select value={kind} onChange={e=>setKind(e.target.value)}>
      {['like','share','repost','comment','reply','dm'].map(value=><option key={value}>{value}</option>)}</select></Field>
      <Field label="Text or note"><input maxLength="1000" value={message} onChange={e=>setMessage(e.target.value)}/></Field></div>
    <Button type="submit">Record interaction</Button>
  </form></Panel>;
}

function Directory({env,refresh,inspect}){
  const [search,setSearch]=useState(''),[limit,setLimit]=useState(48);
  const source=useData(url(prefix+'/agents',env),refresh,4000);
  if(!source.data)return <Load error={source.error}/>;
  const items=source.data.items.filter(item=>(item.name+' '+item.handle+' '+item.identity.expertise.join(' ')).toLowerCase().includes(search.toLowerCase()));
  return <Panel title="Agent Directory" subtitle={number(items.length)+' '+env+' account agents'}
    action={<SearchBox value={search} onChange={setSearch} placeholder="Find an agent or topic"/>}>
    <div className="intel-directory">{items.slice(0,limit).map(item=><button key={item.id} type="button" onClick={()=>inspect({id:item.id,env})}>
      <span className="intel-avatar"><Workflow size={18}/></span><span><strong>{item.name}</strong>
        <small>@{item.handle} · {item.identity.expertise.join(', ')}</small></span><Badge tone={item.state==='ready'?'green':'neutral'}>{item.state}</Badge>
    </button>)}</div>{!items.length&&<Empty title="No matching agents"/>}
    {items.length>limit&&<div className="intel-body"><Button onClick={()=>setLimit(limit+48)}>Show more</Button></div>}
  </Panel>;
}

function AgentInspector({target,refresh,close,change}){
  const path=url(prefix+'/agents/'+target.id,target.env);
  const data=useData(path,refresh,3000);
  const item=data.data;
  return <Drawer title={item?.name||'Agent inspector'} subtitle={item?'@'+item.handle:''} onClose={close}>
    {!item?<Load error={data.error}/>:<div className="intel-stack">
      <Panel title="Identity" action={<Badge>{item.state}</Badge>}><div className="intel-body">
        <Definition entries={[
          ['Role',item.identity.editorial_identity],['Expertise',item.identity.expertise.join(', ')],['Style',item.identity.style],
          ['Language',item.identity.languages.join(', ')],['Audience',item.identity.audience.market+' · '+item.identity.audience.recorded_followers+' recorded followers'],
          ['Objectives',item.identity.objectives.join('. ')],['Tools',item.identity.tools.join(', ')],['Token limit',item.token_budget],
        ]}/><Button disabled={item.state==='working'} onClick={()=>change(path.slice(prefix.length),'PATCH',{state:item.state==='paused'?'ready':'paused'})}>
          {item.state==='paused'?'Resume agent':'Pause agent'}</Button></div></Panel>
      <Panel title="Decisions, tools and model use"><TaskList items={item.activity}/></Panel>
      <Panel title="Memory">{item.memory.length?item.memory.map(m=><div className="intel-record" key={m.id}><Badge>{m.topic}</Badge><p>{m.text}</p></div>):<Empty title="No memories recorded"/>}</Panel>
      <Panel title="Available knowledge">{item.knowledge?.length?item.knowledge.map(k=><div className="intel-record" key={k.id}><Badge>{k.provenance}</Badge><p>{k.text}</p></div>):<Empty title="No knowledge sources available"/>}</Panel>
      <Panel title="Relationships">{item.relationships.length?item.relationships.map(e=><div className="intel-record" key={e.id}>{e.kind} · {e.source===item.id?e.target:e.source} × {e.weight}</div>):<Empty title="No relationships recorded"/>}</Panel>
      <Panel title="Verified publications">{item.publications.length?item.publications.map(p=><div className="intel-record" key={p.id}>{p.name}</div>):<Empty title="No verified publications"/>}</Panel>
    </div>}
  </Drawer>;
}

function RunPicker({run,runs,select}){
  return <select aria-label="Experiment" value={run?.id||''} onChange={e=>select(e.target.value)}>
    {!runs.length&&<option value="">No experiments</option>}{runs.map(item=><option value={item.id} key={item.id}>{item.name}</option>)}
  </select>;
}

function Graph({env,run,runs,select,refresh,inspect}){
  const [kind,setKind]=useState('all'),[focus,setFocus]=useState(null);
  const source=useData(env==='live'?prefix+'/live-graph':run?prefix+'/experiments/'+run.id+'/graph':null,refresh);
  const graph=useMemo(()=>{
    if(!source.data)return {nodes:[],edges:[]};
    const ordered=['account','agent','topic','campaign','publication','conversation','creative','performance'].filter(kind=>source.data.nodes.some(n=>n.kind===kind));
    const matching=new Set(source.data.nodes.filter(n=>n.kind===kind).map(n=>n.id));
    const neighbors=new Set(source.data.edges.flatMap(e=>matching.has(e.source)?[e.target]:matching.has(e.target)?[e.source]:[]));
    const entries=source.data.nodes.filter(n=>kind==='all'||matching.has(n.id)||neighbors.has(n.id));
    const counts={};
    const nodes=entries.map(n=>{
      const index=counts[n.kind]||0;
      counts[n.kind]=index+1;
      return {id:n.id,position:{x:ordered.indexOf(n.kind)*180+Math.floor(index/22)*72,y:(index%22)*50+Math.floor(index/22)*18},
        data:{label:n.label,kind:n.kind},className:'intel-node '+n.kind,draggable:true};
    });
    const ids=new Set(nodes.map(n=>n.id));
    const edges=source.data.edges.filter(e=>ids.has(e.source)&&ids.has(e.target)).map((e,i)=>({
      ...e,id:String(i),label:ids.size<40?e.kind:undefined,style:{strokeWidth:Math.min(3,1+e.weight/6)}
    }));
    return {nodes,edges};
  },[source.data,kind]);
  const selected=graph.nodes.find(node=>node.id===focus);
  return <Panel title="Network Graph" subtitle={env==='live'?'Connected accounts and verified publishing records':'Persistent relationships in the selected simulation'} action={env==='simulation'&&<RunPicker {...{run,runs,select}}/>}>
    {env==='simulation'&&!run?<Empty title="Create an experiment to view its graph"/>:!source.data?<Load error={source.error}/>:<>
      <div className="intel-graph-bar"><span>{graph.nodes.length} nodes · {graph.edges.length} relationships</span>
        <select aria-label="Node category" value={kind} onChange={e=>setKind(e.target.value)}>
          {['all','agent','account','topic','publication','conversation','campaign','creative','performance'].map(value=><option key={value}>{value}</option>)}
        </select></div>
      <GraphCanvas key={(run?.id||env)+'-'+kind+'-'+graph.nodes.length} graph={graph} setFocus={setFocus}/>
      {selected&&<div className="intel-body"><Badge>{selected.data.kind}</Badge><h3>{selected.data.label}</h3>
        {selected.data.kind==='agent'&&<Button onClick={()=>inspect({id:selected.id,env})}>Inspect account agent</Button>}
        <Definition entries={graph.edges.filter(e=>e.source===selected.id||e.target===selected.id).slice(0,14).map((e,index)=>
          [e.kind+' · '+(index+1),graph.nodes.find(n=>n.id===(e.source===selected.id?e.target:e.source))?.data.label+' × '+e.weight])}/></div>}
    </>}
  </Panel>;
}

function GraphCanvas({graph,setFocus}){
  const [changes,setChanges]=useState([]);
  return <div className="intel-graph"><ReactFlow nodes={applyNodeChanges(changes,graph.nodes)} edges={graph.edges} fitView minZoom={0.04} colorMode="dark"
    onNodesChange={edits=>setChanges(previous=>[...previous.filter(p=>!edits.some(e=>e.id===p.id&&e.type===p.type)),...edits])}
    onNodeClick={(_,node)=>setFocus(node.id)} nodesConnectable={false} elementsSelectable><Background gap={22}/><Controls showInteractive={false}/></ReactFlow></div>;
}

function duration(value){
  if(value==null)return '—';
  return value>=1000?(value/1000).toFixed(2)+' s':value.toFixed(2)+' ms';
}

function RunOutput({output}){
  const attempt=output.model_attempt||output;
  const model=attempt.model||attempt.requested_model||'—';
  const engine=output.engine==='llm'?'Model decision':output.engine==='deterministic'?(output.model_attempt?'Rules after model attempt':'Rules'):output.engine==='failed'?'Failed':'—';
  return <>
    <Definition entries={[
      ['Execution engine',engine],['Runtime',attempt.runtime==='codex_exec'?'Codex CLI':undefined],['Model',model],['Execution duration',duration(output.execution_duration_ms)],
      ['Model request duration',duration(attempt.model_duration_ms)],['Tokens used',number(attempt.tokens)],
      ['Input tokens',number(attempt.prompt_tokens)],['Output tokens',number(attempt.completion_tokens)],
      ['Estimated cost (USD)',output.usd],[attempt.runtime==='codex_exec'?'Codex run ID':'Provider response ID',attempt.provider_response_id],
      ['Rationale',output.reason],['Execution warning',output.warning||output.error],
    ]}/>
    <pre className="intel-json" aria-label="Structured decision output">{JSON.stringify(output,null,2)}</pre>
  </>;
}

function TaskList({items}){
  return items?.length?items.map(item=>{
    const output=item.output;
    const label=output?.engine==='llm'?output.model:output?.engine==='failed'?'Failed':output?.model_attempt?'Rules fallback':output?.engine==='deterministic'?'Rules':item.state;
    return <details className="intel-record" key={item.id}>
      <summary><span>{item.handle?'@'+item.handle+' · ':''}{item.phase} {item.title?'· '+item.title:''}</span>
        <Badge tone={output?.engine==='llm'?'green':undefined}>{label}</Badge>
        {output?.execution_duration_ms!=null&&<span className="intel-run-time"> · {duration(output.execution_duration_ms)} · {output.tokens==null?'tokens unavailable':number(output.tokens)+' tokens'}</span>}
      </summary>
      {output&&<><p>{output.text||output.reason||output.error||output.subject}</p><RunOutput output={output}/></>}
    </details>;
  }):<Empty title="No decisions recorded" text="Start an experiment with an original post to generate events."/>;
}

function Activity({env,run,runs,select,refresh}){
  const data=useData(env==='simulation'&&run?prefix+'/activity?run='+encodeURIComponent(run.id):null,refresh,3000);
  return <Panel title="Activity Stream" subtitle="Recorded orchestration and decision history" action={env==='simulation'&&<RunPicker {...{run,runs,select}}/>}>
    {env==='live'?<Empty title="No autonomous live activity" text="Genuine incoming interactions are shown in Conversations."/>:
      !run?<Empty title="No experiments"/>:!data.data?<Load error={data.error}/>:<TaskList items={data.data.items}/>}
  </Panel>;
}

function Conversations({env,run,runs,select,refresh,change}){
  const [active,setActive]=useState(''),[text,setText]=useState(''),[review,setReview]=useState(null);
  const path=url(prefix+'/conversations',env)+(env==='simulation'&&run?'&run='+encodeURIComponent(run.id):'');
  const data=useData(path,refresh,3000);
  const items=data.data?.items||[];
  const thread=items.find(item=>item.id===active)||items[0];
  async function reply(){
    const result=await change('/conversations/'+thread.id+'/draft','POST',{text});
    if(result){setText(result.suggestion||'');setReview(result.review?result:null);}
  }
  return <div className="intel-split"><Panel title={env==='live'?'Instagram inbox':'Lab conversations'}
    action={env==='simulation'&&<RunPicker {...{run,runs,select}}/>}>
    {!data.data?<Load error={data.error}/>:items.length?<div className="intel-run-list">{items.map(item=><button type="button"
      key={item.id} aria-pressed={thread?.id===item.id} onClick={()=>{setActive(item.id);setText('');setReview(null);}}>
      <span>{item.title}<small>{item.messages.length} events · {item.channel}</small></span></button>)}</div>:
      <Empty title="No conversations" text={env==='live'?'Check account collection permissions in Performance Intelligence.':'Simulated conversations appear after agents engage with a lab publication.'}/>}
  </Panel><Panel title={thread?.title||'Conversation history'}>
    {thread?<><div className="intel-timeline">{thread.messages.map(message=><div className="intel-record" key={message.id}>
      <div className="intel-message-meta"><strong>{message.handle?'@'+message.handle:thread.title}</strong><Badge>{message.kind}</Badge><span>{message.state}</span></div>
      <p>{message.text}</p>{message.state==='review'&&<div className="intel-actions">
        <Button onClick={()=>change('/conversations/'+thread.id+'/reply/'+message.id,'POST',{action:'reject'})}>Reject draft</Button>
        {thread.channel==='comment'&&<Button tone="primary" onClick={()=>change('/conversations/'+thread.id+'/reply/'+message.id,'POST',{action:'approve-and-send'})}>Approve and send reply</Button>}
      </div>}</div>)}</div>
      {env==='live'&&<div className="intel-form"><Field label="Reply for review"><textarea rows="3" maxLength="1000" value={text} onChange={e=>setText(e.target.value)}/></Field>
        {review&&<div className="intel-record"><p>{review.review}</p>{review.references?.map(ref=><p key={ref.id}>{ref.provenance} · {ref.text}</p>)}</div>}
        <Button onClick={reply}>{text.trim()?'Save draft for review':'Suggest acknowledgement'}</Button></div>}</>:<Empty title="Select a conversation"/>}
  </Panel></div>;
}

function Knowledge({env,run,refresh,change}){
  const [topic,setTopic]=useState(''),[text,setText]=useState(''),[provenance,setProvenance]=useState('');
  const [query,setQuery]=useState(''),[submitted,setSubmitted]=useState('');
  const scope=env==='simulation'&&run?'&run='+encodeURIComponent(run.id):'';
  const data=useData(url(prefix+'/knowledge',env)+scope,refresh);
  const recs=useData(submitted?url(prefix+'/recommendations',env)+scope+'&topic='+encodeURIComponent(submitted):null,refresh);
  return <div className="intel-stack"><div className="intel-split"><Panel title="Add a source"><form className="intel-form" onSubmit={async e=>{
    e.preventDefault();
    const result=await change(url('/knowledge',env),'POST',{topic,text,provenance,run_id:env==='simulation'?run?.id:undefined});
    if(result){setTopic('');setText('');setProvenance('');}
  }}><Field label="Topic"><input required value={topic} onChange={e=>setTopic(e.target.value)}/></Field>
    <Field label="Source or provenance"><input required value={provenance} onChange={e=>setProvenance(e.target.value)}/></Field>
    <Field label="Evidence or operator feedback"><textarea required rows="4" value={text} onChange={e=>setText(e.target.value)}/></Field>
    <Button type="submit" icon={Plus}>Save source</Button></form></Panel>
    <Panel title="Shared Knowledge" subtitle={env==='simulation'?'Simulation sources and experiment findings':'Live editorial references'}>
      {!data.data?<Load error={data.error}/>:data.data.items.length?data.data.items.map(item=><div className="intel-record" key={item.id}>
        <div className="intel-tags"><Badge>{item.topic}</Badge><Badge>{item.provenance}</Badge></div><p>{item.text}</p>
      </div>):<Empty title="No references stored"/>}
    </Panel></div>
    <Panel title="Evidence for the next editorial test"><form className="intel-form" onSubmit={e=>{e.preventDefault();setSubmitted(query.trim());}}>
      <Field label="Topic"><input required value={query} onChange={e=>setQuery(e.target.value)} placeholder="e.g. watches"/></Field>
      <Button type="submit">Find related evidence</Button></form>
      {submitted&&(!recs.data?<Load error={recs.error}/>:recs.data.sources.length||recs.data.observations.length?<div className="intel-body">
        {recs.data.sources.map(source=><div className="intel-record" key={source.id}><Badge>{source.provenance}</Badge><p>{source.text}</p></div>)}
        {recs.data.observations.map(item=><div className="intel-record" key={item.id}><strong>{item.title}</strong>
          <p>{env==='live'?(item.observation?.value==null?'Reach unavailable':number(item.observation.value)+' observed reach'):item.interactions+' simulated interactions'}</p></div>)}
        {recs.data.hypothesis&&<div className="intel-record"><Badge>Hypothesis</Badge><p>{recs.data.hypothesis}</p></div>}
      </div>:<Empty title="No matching evidence"/>)}
    </Panel></div>;
}

function Performance({env,refresh,change}){
  const data=useData(url(prefix+'/performance',env),refresh,5000);
  if(!data.data)return <Load error={data.error}/>;
  return <div className="intel-stack">
    {env==='simulation'?<Panel title="Simulation performance" subtitle="Lab activity recorded inside each experiment">
      {data.data.experiments.length?data.data.experiments.map(item=><div className="intel-record" key={item.id}>
        <strong>{item.name}</strong><p>{item.posts} posts · {item.threads} threads · {item.used} execution actions</p></div>):<Empty title="No experiments recorded"/>}</Panel>:
    <Panel title="Instagram collection" subtitle="Account capabilities are based on saved Instagram authorisations">
      {data.data.accounts.length?data.data.accounts.map(account=><div className="intel-record" key={account.id}><strong>@{account.handle}</strong>
        <Definition entries={Object.entries(account.capabilities).map(([capability,issue])=>[capability,issue||'Permission granted'])}/>
        {account.sync&&<p>{account.sync.error||account.sync.state}</p>}
        <Button icon={Radio} disabled={Object.values(account.capabilities).every(Boolean)||['queued','working'].includes(account.sync?.state)}
          onClick={()=>change('/live-sync','POST',{account_id:account.id})}>Collect data</Button></div>):<Empty title="No authorised accounts"/>}
    </Panel>}
    {env==='live'&&<Panel title="Observed performance" subtitle="Reported Instagram aggregates may include activity from accounts you control">
      {data.data.items.length?data.data.items.map(item=><details key={item.account_id+item.object_id} className="intel-record">
        <summary>{item.format||'Account'} · {item.object_id}</summary>
        <Definition entries={[
          ...Object.entries(item.metrics).map(([key,value])=>[key,value.state==='reported'?number(value.value):value.reason]),
          ...Object.entries(item.ratios).map(([key,value])=>[key.replaceAll('_',' '),Number(value.toFixed(4))]),
        ]}/></details>):<Empty title="No verified observations" text="Collect data from an account with the required permission."/>}
    </Panel>}
  </div>;
}

function System({state,change}){
  if(!state.data)return <Load error={state.error}/>;
  return <Panel title="System Controls" subtitle="Orchestration and model configuration">
    <div className="intel-body"><Definition entries={[
      ['Agent queue',state.data.paused?'Paused':'Enabled'],['Worker heartbeat',state.data.worker],['Storage',state.data.storage],
      ['Language model',state.data.model||'Deterministic fallback'],['Vision model',state.data.vision_model||'Unavailable'],
      ['Provider',state.data.model_provider],
    ]}/><Button icon={state.data.paused?Play:Pause} onClick={()=>change('/system','POST',{paused:!state.data.paused})}>
      {state.data.paused?'Resume Intelligence':'Pause Intelligence'}</Button></div>
  </Panel>;
}
