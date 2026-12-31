import {useRemember} from './common.jsx';
import React,{useEffect,useState} from 'react';
import {CalendarDays,Check,ImagePlus,Instagram,PenLine,MessageCircle,Plus,Sparkles,Trash2,Workflow} from 'lucide-react';
const CampaignFlow=React.lazy(()=>import('./campaign-flow.jsx'));
import {API,api,Badge,Button,date,Empty,Field,go,Modal,Panel,SearchBox,url,useData} from './common.jsx';
import {AssetTermsFields} from './asset-terms.jsx';

export function NewWorkspace({env,onDone,onAdvanced}){
  const brands=useData('/brands').data||[];
  const [brief,remember]=useRemember(env+':new-brief',{});
  const [brand,setBrand]=useState(brief.brand_id||''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  async function create(e){
    e.preventDefault();
    const form=new FormData(e.currentTarget);
    setBusy(true);
    try{
      const brand_id=brand||(await api('/brands','POST',{name:form.get('brand')})).id;
      setBrand(brand_id);remember(prev=>({...prev,brand_id}));
      const cp=await api('/campaigns','POST',{name:form.get('name'),brief:form.get('brief'),brand_id,
        environment:env,objective:'Brand awareness',budget:0,options:{publication_type:'unpaid_editorial',
          editorial_confirmed:true,rights_confirmed:true,creator_fee:0}});
      remember(null);onDone(cp.id);
    }catch(err){setError(err.message);}finally{setBusy(false);}
  }
  return <form className="dialog-body form-grid" onSubmit={create} onChange={e=>{
    const input=e.target;
    if(input.name)remember(prev=>({...prev,[input.name]:input.value}));
  }}>
    <Field label="Campaign name"><input required autoFocus name="name" defaultValue={brief.name} maxLength={100} placeholder="Spring collection"/></Field>
    <Field label="Brand"><select value={brand} onChange={e=>{setBrand(e.target.value);remember(prev=>({...prev,brand_id:e.target.value}));}}><option value="">Create a brand</option>{brands.map(b=><option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>
    {!brand&&<Field label="Brand name"><input required name="brand" defaultValue={brief.brand} maxLength={100}/></Field>}
    <Field label="Brief"><textarea name="brief" defaultValue={brief.brief} rows="3" required maxLength={6000} placeholder="What story should the posts tell?"/></Field>
    <label className="story-check"><input type="checkbox" required/>I’ll use this campaign for unpaid, unsponsored posts on accounts we own, with media we have rights to publish.</label>
    {error&&<p className="form-error">{error}</p>}
    <div className="dialog-actions"><Button type="button" onClick={onAdvanced}>Sponsored or advanced</Button><Button tone="primary" busy={busy}>Create workspace</Button></div>
  </form>;
}

function localInput(iso){
  return iso?new Date(Date.parse(iso)+330*60000).toISOString().slice(0,16):'';
}
const clock=iso=>iso?new Date(iso).toLocaleTimeString('en-US',{timeZone:'Asia/Kolkata',hour:'numeric',minute:'2-digit'}):'Unscheduled';
const day=iso=>iso?date(iso,{weekday:'short',day:'numeric',month:'short',year:'numeric'}):'Unscheduled';
const when=iso=>iso?day(iso)+' · '+clock(iso):'Unscheduled';

function buildStory(cp){
  const jobs=new Map(cp.jobs.map(j=>[j.assignment_id,j]));
  const assets=new Map(cp.assets.map(a=>[a.id,a]));
  const linked=new Set(cp.story.posts.map(p=>p.assignment_id));
  const posts=[...cp.story.posts.map(p=>({...p,post_id:p.id})),
    ...cp.assignments.filter(a=>!linked.has(a.id)).map(a=>({...a,assignment_id:a.id,due:a.scheduled,
      caption:assets.get(a.asset_id)?.caption,media_type:assets.get(a.asset_id)?.media_type}))].map(p=>{
    const job=jobs.get(p.assignment_id);
    return {...p,job,kind:'post',status:job?.state||(p.assignment_id?'Proposed':p.media_status==='Draft'?'Review media':'Draft'),
      time:job?.state==='Verified'?job.updated:job?.due||p.due,comments:[]};
  });
  const comments=cp.story.comments.map(c=>{
    const parent=posts.find(p=>c.post_id?p.post_id===c.post_id:p.job?.id===c.job_id);
    const card={...c,kind:c.kind||'comment',parent,handle:c.commenter_handle||parent?.handle,
      status:c.status||(c.approved?cp.archived||cp.state==='Cancelled'?'Cancelled':cp.state==='Paused'?'Paused':parent?.job?.state==='Verified'?'Scheduled':['Failed','Blocked','Unknown outcome'].includes(parent?.job?.state)?'Blocked':'Waiting for post':'Draft'),
      time:c.status==='Sent'?c.updated:c.approved==null?c.created:c.due};
    if(parent)parent.comments.push(card);
    return card;
  });
  const compare=(a,b)=>(a.time||'').localeCompare(b.time||'')||a.id.localeCompare(b.id);
  return {posts:posts.sort(compare),events:[...posts,...comments].sort(compare)};
}

function validTarget(p){
  return (p.post_id||p.job)&&!['Failed','Blocked','Cancelled','Unknown outcome'].includes(p.job?.state);
}

const kinds={post:'Post',comment:'Comment'};

function previewText(writer,cp,handle,caption=''){
  if(writer.mode!=='template')return 'Claude will draft the copy when you run the writer.';
  const fields={campaign:cp.name,brand:cp.brand,brief:cp.brief,account:handle||'{account}',post:caption};
  return writer.instructions.replace(/\{(brand|campaign|brief|post|account)\}/g,(_,field)=>fields[field]);
}

function PostPreview({asset,file,parent,handle,commentHandle,text,comment,due,generate,post}){
  const [src,setSrc]=useState('');
  useEffect(()=>{
    if(!file){setSrc('');return;}
    const href=URL.createObjectURL(file);
    setSrc(href);
    return ()=>URL.revokeObjectURL(href);
  },[file]);
  const image=src||(asset?.id?API+'/assets/'+asset.id+'/file':'');
  const video=file?.type.startsWith('video/')||asset?.media_type?.startsWith('video/');
  return <aside className="composer-preview">
    <h3><Instagram size={16}/>{generate?'Draft preview':'Preview'}</h3>
    <div className="post-preview">
      <div className="preview-account"><span><Instagram size={16}/></span>{handle?'@'+handle:'Select an account'}</div>
      {image?video?<video src={image} controls/>:<img src={image} alt="Selected media"/>:<div className="preview-placeholder"><ImagePlus size={26}/>No media attached</div>}
      <p>{post?text||'Your caption will appear here.':parent?.caption||parent?.asset}</p>
      {post&&asset?.disclosure_mode==='required'&&asset.disclosure&&<p>{asset.disclosure}</p>}
      {comment&&<p className="preview-comment"><MessageCircle size={14}/><span>{commentHandle&&<strong>@{commentHandle} </strong>}{comment}</span></p>}
    </div>
    <small><CalendarDays size={15}/>{when(due)}{due&&' IST'}</small>
  </aside>;
}

function Composer({cp,card,posts,close,save}){
  const post=card.kind==='post',live=cp.environment==='live';
  const [generate,setGenerate]=useState(!!card.generate);
  const [writer,setWriter]=useState(()=>card.writer||writerDefaults(cp,card.kind));
  const [followup,setFollowup]=useState(false);
  const [commentWriter,setCommentWriter]=useState(()=>writerDefaults(cp,'comment'));
  const accounts=useData(url('/accounts',cp.environment));
  const [commenter,setCommenter]=useState(card.commenter_id||'');
  const library=useData(post?'/assets':null);
  const [account,setAccount]=useState(card.account_id||'');
  const draftKey=['story',cp.id,card.kind,card.id||card.parent?.id||'new',card.updated||''].join(':');
  const [text,setText]=useRemember(draftKey,card.caption||card.message||''),[asset,setAsset]=useState(card.asset_id||'');
  const [file,setFile]=useState(null),[uploaded,setUploaded]=useState(null);
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[remove,setRemove]=useState(false);
  const media=(library.data||[]).filter(a=>(!a.brand_id||a.brand_id===cp.brand_id)&&a.media_type!=='application/pdf');
  if(uploaded)media.unshift(uploaded);
  const targets=posts.filter(validTarget);
  const [parent,setParent]=useState(card.parent?.id||targets[0]?.id||'');
  const chosen=targets.find(p=>p.id===parent);
  const [approve,setApprove]=useState(!!card.approved);
  const [dateTime,setDateTime]=useState(()=>localInput(card.due||(card.id?null:new Date(Math.max(Date.now(),post?0:Date.parse(chosen?.time)||0)+15*60000))));
  const due=dateTime?dateTime+':00+05:30':null;
  const switching=!post&&!generate&&!card.agent;
  const author=switching&&commenter?accounts.data?.find(a=>a.id===commenter):null;
  const handle=post?accounts.data?.find(a=>a.id===account)?.handle:chosen?.handle;
  const commentHandle=author?.handle||(switching&&commenter?card.commenter_handle:handle);
  const copy=generate?previewText(writer,cp,handle,chosen?.caption):text;
  const comment=post?(generate&&followup?previewText(commentWriter,cp,handle,copy):''):copy;
  const missingProvider=generate&&!cp.story.available&&(writer.mode==='claude'||(followup&&commentWriter.mode==='claude'));

  async function submit(e){
    e.preventDefault();
    if(busy)return;
    const form=new FormData(e.currentTarget);
    setBusy(true);setError('');
    try{
      let asset_id=asset;
      if(asset==='upload'&&!remove){
        form.set('brand_id',cp.brand_id);
        form.set('caption',generate?'':text);
        const result=await api('/assets/upload','POST',form);
        asset_id=result.id;
        setUploaded(result);setAsset(asset_id);setFile(null);
      }
      await save({kind:card.kind,id:card.id,action:remove?'delete':generate?'generate':'save',
        due,text,approved:approve,confirm:form.get('confirm'),
        ...(switching&&{commenter_id:commenter}),
        ...(generate&&{[card.kind+'_writer']:writer}),
        ...(generate&&post&&followup&&{followup:true,comment_writer:commentWriter,delay:Number(form.get('delay'))}),
        ...(post?{account_id:account,asset_id}:chosen?.post_id?{post_id:chosen.post_id}:{job_id:chosen?.job?.id})});
      setText('');close();
    }catch(err){setError(err.message);}finally{setBusy(false);}
  }
  const title=remove?'Remove '+card.kind:card.id?'Edit '+card.kind:generate?kinds[card.kind]+' writer':'Add '+card.kind;
  const selectParent=id=>{
    const target=targets.find(p=>p.id===id);
    setParent(id);setApprove(false);
    if(target?.time&&(!due||Date.parse(due)<Date.parse(target.time)))setDateTime(localInput(new Date(Date.parse(target.time)+15*60000)));
  };
  return <Modal title={title} wide={!remove} description={cp.name+' · '+(live?'Live Instagram':'Simulation')} onClose={()=>{if(!busy)close();}}>
    <form className="composer" onSubmit={submit}>
      {remove?<p className="dialog-body">Remove this {card.kind}{post?' and its attached comments':''} from the storyboard?</p>:<div className="composer-grid">
        <div className="form-grid dialog-body">
          {!card.id&&<div className="compose-mode">
            <button type="button" aria-pressed={!generate} onClick={()=>setGenerate(false)}><PenLine size={15}/>Write manually</button>
            <button type="button" aria-pressed={generate} onClick={()=>{setGenerate(true);setApprove(false);}}><Sparkles size={15}/>Use writer</button>
          </div>}
          {post?<Field label="Publishing account"><select required name="account_id" value={account} onChange={e=>setAccount(e.target.value)}>
            <option value="">Choose an account</option>{accounts.data?.map(a=><option key={a.id} value={a.id} disabled={a.status!=='Ready'}>@{a.handle}{a.status!=='Ready'?' · '+a.status:''}</option>)}
          </select></Field>:<Field label="Post to comment on"><select required value={parent} onChange={e=>selectParent(e.target.value)}><option value="">Choose a post</option>{targets.map(p=><option value={p.id} key={p.id}>@{p.handle} · {(p.caption||p.asset||'Post').slice(0,64)} · {when(p.time)}</option>)}</select></Field>}
          {switching&&<Field label="Comment as"><select value={commenter} onChange={e=>{setCommenter(e.target.value);setApprove(false);}}>
            <option value="">Post owner{chosen&&' · @'+chosen.handle}</option>
            {commenter&&!author&&<option disabled value={commenter}>{card.commenter_handle?'@'+card.commenter_handle:'Account unavailable'}</option>}
            {accounts.data?.filter(a=>a.id!==chosen?.account_id||a.id===commenter).map(a=><option key={a.id} value={a.id} disabled={a.status!=='Ready'}>@{a.handle}{a.status!=='Ready'?' · '+a.status:''}</option>)}
          </select></Field>}
          {post&&accounts.data&&!accounts.data.some(a=>a.status==='Ready')&&<a className="text-button" href="#/network">Manage publishing accounts</a>}
          {generate&&<WriterFields cp={cp} kind={card.kind} value={writer} change={setWriter}/>}
          {post&&<Field label="Media"><select value={asset} onChange={e=>{setAsset(e.target.value);setFile(null);if(!text)setText(media.find(a=>a.id===e.target.value)?.caption||'');}}>
            <option value="">Attach later</option><option value="upload">Upload new media</option>{media.map(a=><option key={a.id} value={a.id}>{a.name} · {a.status}</option>)}
          </select></Field>}
          {asset==='upload'&&<><input type="file" name="file" required accept="image/*,video/mp4" onChange={e=>setFile(e.target.files[0])}/><AssetTermsFields editorial={cp.options.publication_type==='unpaid_editorial'}/></>}
          {!generate&&<Field label={post?'Caption':'Comment'}><textarea rows={4} required maxLength={post?2200:1000} value={text} onChange={e=>setText(e.target.value)}/></Field>}
          <Field label="Date and time (IST)" help={post?'Delivery requires an approved and scheduled plan.':'Comments wait for the post to be verified.'}>
            <input type="datetime-local" name="due" value={dateTime} onChange={e=>setDateTime(e.target.value)} required={approve}/>
          </Field>
          {!post&&!generate&&<label className="story-check"><input type="checkbox" checked={approve} onChange={e=>setApprove(e.target.checked)}/>Approve this comment for {live?'public posting':'simulation'} at the selected time</label>}
          {approve&&live&&<Field label="Type PUBLISH LIVE"><input name="confirm" required pattern="PUBLISH LIVE"/></Field>}
          {generate&&post&&<label className="story-check"><input type="checkbox" checked={followup} onChange={e=>setFollowup(e.target.checked)}/>Pass the caption to the comment writer</label>}
          {generate&&post&&followup&&<>
            <WriterFields cp={cp} kind="comment" value={commentWriter} change={setCommentWriter}/>
            <Field label="Minutes after the post"><input type="number" name="delay" min="0" max="10080" defaultValue="15" required/></Field>
          </>}
          {generate&&<p className="muted">Running saves the writer settings and creates drafts for review. Nothing publishes automatically.</p>}
          {post&&card.id&&<p className="muted">Changes reset plan review and any approvals for attached comments.</p>}
        </div>
        <PostPreview asset={post?media.find(a=>a.id===asset):chosen?.asset_id?{id:chosen.asset_id,media_type:chosen.media_type}:null} file={file} parent={chosen} text={copy} {...{handle,commentHandle,comment,due,generate,post}}/>
      </div>}
      <div className="composer-footer">
        {(error||accounts.error||library.error)&&<div role="alert" className="form-error">{error||accounts.error||library.error}</div>}
        <div className="dialog-actions">
          {!card.id&&<Button type="button" className="preview-jump" onClick={e=>e.currentTarget.form.querySelector('.composer-preview').scrollIntoView({block:'center'})}>Preview</Button>}
          {card.id&&<Button type="button" disabled={busy} icon={Trash2} onClick={()=>setRemove(!remove)}>{remove?'Back':'Remove'}</Button>}
          <Button type="button" disabled={busy} onClick={close}>Cancel</Button>
          <Button tone={remove?'danger':'primary'} disabled={busy||(!remove&&(missingProvider||(switching&&commenter&&author?.status!=='Ready')))}>{busy?'Working…':remove?'Confirm removal':generate?followup?'Run both writers':'Run writer':approve?'Schedule comment':'Save draft'}</Button>
        </div>
      </div>
    </form>
  </Modal>;
}
function writerDefaults(cp,kind){
  const saved=cp.story.agents.find(a=>a.kind===kind);
  if(saved)return saved;
  const template=cp.environment==='simulation'&&!cp.story.available;
  return {mode:template?'template':'claude',instructions:template?
    (kind==='post'?'{brand} · {campaign}\n\n{brief}':'What would you like to know about {campaign}?'):
    (kind==='post'?'Write a concise caption with a specific opening and one clear call to action.':'Add one useful follow-up question in the same voice.')};
}

function WriterFields({cp,kind,value,change}){
  const template=value.mode==='template';
  return <>
    {cp.environment==='simulation'&&<Field label={kinds[kind]+' writer'}><select value={value.mode} onChange={e=>change({mode:e.target.value,instructions:''})}>
      <option value="template">Local template · no AI</option><option value="claude" disabled={!cp.story.available}>Claude{!cp.story.available?' · unavailable':''}</option>
    </select></Field>}
    <Field label={kinds[kind]+(template?' template':' instructions')} help={template?'Use {brand}, {campaign}, {brief}, {account}'+(kind==='comment'?' or {post}.':'.'):null}>
      <textarea required rows={3} maxLength={2000} value={value.instructions} onChange={e=>change({...value,instructions:e.target.value})}/>
    </Field>
    {!template&&!cp.story.available&&<p className="form-error">Configure Claude to run this writer.</p>}
  </>;
}

function Agent({kind,cp,save,open,enabled,sample}){
  const [writer,setWriter]=useState(()=>writerDefaults(cp,kind)),[error,setError]=useState('');
  const saved=cp.story.agents.find(a=>a.kind===kind);
  const changed=writer.instructions!==saved?.instructions||writer.mode!==saved?.mode;
  const post=kind==='post', unavailable=writer.mode==='claude'&&!cp.story.available;
  const locked=post&&!enabled;
  const Icon=post?Instagram:MessageCircle;
  const [saving,setSaving]=useState(false);
  async function configure(){
    setSaving(true);setError('');
    try{await save({kind,...writer,action:'configure'});}
    catch(e){setError(e.message);}
    finally{setSaving(false);}
  }
  return <Panel className="writer-card">
    <header className="writer-heading">
      <span><Icon size={21}/></span>
      <div><h2>{post?'Post writer':'Comment writer'}</h2>
        <p>{post?'Draft a caption from the campaign brief.':'Follow up as the author of an existing post.'}</p></div>
    </header>
    <div className="writer-body">
      <fieldset disabled={locked||saving}>
        <WriterFields cp={cp} kind={kind} value={writer} change={setWriter}/>
      </fieldset>
      {writer.mode==='template'&&<div className="writer-example">
        <strong>Example{sample&&' for @'+sample.handle}</strong>
        <p>{previewText(writer,cp,sample?.handle,sample?.caption||'{post}')||'Enter a template to preview the draft.'}</p>
      </div>}
      {!enabled&&<p className="muted">{post?'Posts are locked after plan approval.':'Add an eligible post to draft a comment.'}</p>}
      {error&&<p role="alert" className="form-error">{error}</p>}
      <div className="writer-actions">
        {changed?<Button disabled={!writer.instructions.trim()||saving||locked} onClick={configure}>{saving?'Saving…':'Save instructions'}</Button>:<span><Check size={15}/>Saved</span>}
        <Button tone="primary" icon={Sparkles} disabled={!enabled||saving||unavailable||!writer.instructions.trim()} onClick={()=>open({kind,generate:true,writer,parent:post?null:sample})}>Draft {kind}</Button>
      </div>
    </div>
  </Panel>;
}

const complete=item=>['Verified','Sent','Failed','Skipped','Cancelled','Unknown outcome'].includes(item.status);
function Timeline({events,inspect,locate,canComment,editable,active,open}){
  const [range,setRange]=useState(()=>events.some(i=>!complete(i))?'Upcoming & drafts':'All dates');
  const [filter,setFilter]=useState('All'),[query,setQuery]=useState(''),[limit,setLimit]=useState(24);
  const needle=query.trim().replace(/^@/,'').toLowerCase();
  const timeline=events.filter(item=>
    (range==='All dates'||(range==='History')===complete(item))&&
    (filter==='All'||(filter==='Posts')===(item.kind==='post'))&&
    [item.handle,item.caption,item.asset,item.message,item.comment_text,item.status,item.parent?.caption].join(' ').toLowerCase().includes(needle)
  );
  if(range==='History')timeline.reverse();
  const reset=()=>{setQuery('');setRange('All dates');setFilter('All');setLimit(24);};
  return <div className="story-timeline">
    <div className="story-tools">
      <SearchBox value={query} onChange={v=>{setQuery(v);setLimit(24);}} placeholder="Search timeline…"/>
      <select aria-label="Timeline dates" value={range} onChange={e=>{setRange(e.target.value);setLimit(24);}}>
        {['All dates','Upcoming & drafts','History'].map(r=><option key={r}>{r}</option>)}
      </select>
      <select aria-label="Timeline filter" value={filter} onChange={e=>{setFilter(e.target.value);setLimit(24);}}>
        {['All','Posts','Comments'].map(f=><option key={f}>{f}</option>)}
      </select>
      <div className="inline">
        {canComment&&<Button icon={MessageCircle} onClick={()=>open({kind:'comment'})}>Add comment</Button>}
        {editable&&<Button icon={Plus} tone="primary" onClick={()=>open({kind:'post'})}>Add post</Button>}
      </div>
    </div>
    <div className="timeline-total" aria-live="polite">{timeline.length} of {events.length} entries · All times IST</div>
    {!timeline.length&&<Empty icon={CalendarDays} title={events.length?'No matching entries':'No timeline entries'} text={events.length?'Try a different handle, date range or type.':'Posts and follow-ups appear here as you add them.'}/>}
    {!timeline.length&&events.length>0&&<Button onClick={reset}>Show all entries</Button>}
    {timeline.slice(0,limit).map((item,i)=>{
      const post=item.kind==='post',Icon=post?Instagram:MessageCircle;
      const canInspect=post?(item.job||item.asset_id||editable):item.approved==null||item.item_id||active;
      return <React.Fragment key={item.id}>
        {(!i||day(timeline[i-1].time)!==day(item.time))&&<h3>{day(item.time)}</h3>}
        <article className="timeline-event">
          <button className="story-row" disabled={!canInspect} onClick={()=>inspect(item)}>
            <time dateTime={item.time||undefined}>{item.time?clock(item.time):'—'}</time>
            <span className={'event-type'+(post?' post':'')}><Icon size={17}/></span>
            <span className="event-summary"><strong>{item.handle?'@'+item.handle:'Account unavailable'} <span>{item.kind}</span></strong>
              <span>{item.caption||item.message||item.comment_text||item.asset||'Untitled draft'}</span>
              {item.parent&&<small>On {item.parent.caption||item.parent.asset}</small>}
              {item.error&&<span className="form-error">{item.error}</span>}
            </span>
            <Badge>{item.status}</Badge>
          </button>
          {(post||item.parent)&&<button className="icon-btn" title="Show in storyboard" aria-label={'Show '+item.kind+' in storyboard'} onClick={()=>locate(item.id)}><Workflow size={17}/></button>}
        </article>
      </React.Fragment>;
    })}
    {timeline.length>limit&&<Button onClick={()=>setLimit(limit+24)}>Show more</Button>}
  </div>;
}

export default function Storyboard({cp,tab,invalidate,toast,onJob,onAsset}){
  const [card,open]=useState(null);
  const [focus,setFocus]=useState('');
  const {posts,events}=buildStory(cp);
  async function advance(post){
    try{
      const result=await api('/campaigns/'+cp.id+'/simulate-branch','POST',{job_id:post.job.id});
      invalidate();
      toast(result.advanced?'Branch queued for simulation.':'This branch is already due.');
    }catch(err){toast(err.message,true);}
  }
  const editable=cp.workflow.actions.includes('edit');
  const active=!cp.archived&&cp.state!=='Cancelled';
  const canReply=p=>active&&validTarget(p);
  const sample=posts.find(canReply);
  const canComment=!!sample;
  function locate(id){setFocus(id);go('/campaigns/'+cp.id);}
  const save=async data=>{
    const result=await api('/campaigns/'+cp.id+'/story','POST',data);
    invalidate();
    toast(data.action==='configure'?'Writer saved.':data.action==='delete'?'Removed.':data.action==='generate'?data.followup?'Post and comment drafted.':'Draft ready for review.':'Storyboard updated.');
    if(data.action!=='delete'&&result.id){
      setFocus(result.id);
      if(tab!=='Storyboard')go('/campaigns/'+cp.id);
    }
  };
  function inspect(item){
    if(item.kind==='post'){
      if(item.post_id&&editable)open(item);
      else if(item.job)onJob(item.job.id);
      else if(item.asset_id)onAsset(item.asset_id);
    }else if(item.approved==null||item.item_id)go('/engagement');
    else if(active)open(item);
  }
  return <section className={tab==='Storyboard'?'story story-canvas':'story'}>
    {tab==='Storyboard'&&editable&&cp.account_ids.some(id=>!posts.some(p=>p.account_id===id&&p.post_id))&&
      <div className="notice">The plan will also match selected accounts without a storyboard post to campaign creatives. Review these accounts in Edit campaign.</div>}
    {tab==='Agents'?<div className="writer-settings">
      <h2>Campaign writers</h2>
      <p>Writers create drafts on request. Review them on the storyboard before scheduling.</p>
      {active?<div className="split">{['post','comment'].map(kind=><Agent key={kind} {...{kind,cp,save,open,sample}} enabled={kind==='post'?editable:canComment}/>)}</div>:<Empty title="This campaign is closed"/>}
    </div>:tab==='Timeline'?<Timeline {...{events,inspect,locate,canComment,editable,active,open}}/>:<React.Suspense fallback={<div className="load">Loading canvas…</div>}><CampaignFlow {...{cp,posts,editable,active,inspect,open,onAsset,canComment,canReply,advance,focus,setFocus}}/></React.Suspense>}
    {card&&<Composer cp={cp} card={card} posts={posts} close={()=>open(null)} save={save}/>}
  </section>;
}
