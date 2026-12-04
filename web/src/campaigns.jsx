import React,{useMemo,useState} from 'react';
import { ArrowLeft, ArrowRight, CalendarDays, Check, ChevronRight, Copy, Download, FileImage, GitFork, Plus, Radio, ShieldCheck, Sparkles, TriangleAlert, Upload, Users } from 'lucide-react';
import { API, api, Badge, BrandIcon, Button, DataTable, date, Definition, Empty, Field, go, LinkButton, Load, Modal, money, number, PageHead, Pager, Panel, SearchBox, Tabs, url, useData } from './common.jsx';
import { CampaignTable, Chart, EventList } from './overview.jsx';
import PublicationSchedule from './schedule.jsx';
import {AssetTermsFields,disclosureLabel} from './asset-terms.jsx';

export const MARKETS=['Delhi NCR','Mumbai','Pune','Bengaluru','Hyderabad','Chennai','Kolkata','Ahmedabad','Chandigarh','Jaipur'];
const LANGUAGES=['English','Hindi','Marathi','Telugu','Tamil','Bengali','Gujarati','Punjabi'];
const OBJECTIVES=['Brand awareness','Product launch','Website traffic','Lead generation','Creator partnerships','Event promotion','Product education'];
const STEP_NAMES=['Campaign brief','Audience','Distribution','Creative assets','Budget & schedule','Intelligent plan','Final review'];
const STATES=['All campaigns','Running','Scheduled','Awaiting Approval','Draft','Completed','Failed','Paused','Cancelled'];
const CURRENCIES=['INR','USD','EUR','GBP','AUD','CAD','SGD','AED'];

export default function Campaigns({env,refresh,onCreate}){
  const {data,error}=useData(url('/campaigns',env),refresh,2500);
  const [query,setQuery]=useState(''),[filter,setFilter]=useState(()=>localStorage.getItem('relay-campaign-filter')||STATES[0]),[sort,setSort]=useState('Priority'),[page,setPage]=useState(1);
  if(!data)return <Load error={error}/>;
  const items=data.filter(c=>(filter===STATES[0]||c.state===filter)&&[c.name,c.brand,c.id,c.objective].join(' ').toLowerCase().includes(query.toLowerCase()));
  if(sort==='Name')items.sort((a,b)=>a.name.localeCompare(b.name));
  if(sort==='Latest')items.sort((a,b)=>b.updated.localeCompare(a.updated));
  if(sort==='Budget')items.sort((a,b)=>b.budget-a.budget);
  return <><PageHead title="Campaigns" description="Plan, review and distribute sponsored campaigns across your network." actions={<Button tone="primary" icon={Plus} onClick={onCreate}>New campaign</Button>}/>
    <Panel><div className="toolbar"><SearchBox value={query} onChange={v=>{setQuery(v);setPage(1);}} placeholder="Search campaigns…"/><select aria-label="Campaign status" value={filter} onChange={e=>{setFilter(e.target.value);localStorage.setItem('relay-campaign-filter',e.target.value);setPage(1);}}>{STATES.map(s=><option key={s}>{s}</option>)}</select><select aria-label="Sort campaigns" value={sort} onChange={e=>setSort(e.target.value)}>{['Priority','Name','Latest','Budget'].map(k=><option key={k}>{k}</option>)}</select></div>
      <CampaignTable items={items.slice((page-1)*12,page*12)}/><Pager page={page} total={items.length} setPage={setPage}/></Panel></>;
}

export function AssetPreview({asset,small=false}){
  const href=API+'/assets/'+asset.id+'/file';
  if(asset.media_type.startsWith('image/'))return <img className="asset-image" src={href} alt={asset.name} loading={small?'lazy':'eager'}/>;
  if(asset.media_type.startsWith('video/')&&!small)return <video className="asset-image" src={href} controls preload="metadata"/>;
  return <span className="asset-placeholder"><FileImage size={small?21:37}/><span>{asset.media_type.startsWith('video/')?'MP4 video':'PDF document'}</span></span>;
}

export function UploadForm({brands,initialBrand='',editorial=false,onClose,onSave}){
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[fileName,setFileName]=useState('');
  async function submit(e){
    e.preventDefault();setBusy(true);setError('');
    const form=new FormData(e.currentTarget);
    if(!form.get('name'))form.delete('name');
    try{onSave(await api('/assets/upload','POST',form));}catch(err){setError(err.message);}finally{setBusy(false);}
  }
  return <form className="dialog-body form-grid" onSubmit={submit}>
    <label className="drop"><Upload size={22}/><strong>{fileName||'Choose a creative file'}</strong><small>JPEG, PNG, WebP, MP4 or PDF · up to 32 MB</small><input aria-label="Creative file" required name="file" type="file" accept=".jpg,.jpeg,.png,.webp,.pdf,.mp4" onChange={e=>setFileName(e.target.files[0]?.name||'')}/></label>
    <div className="field-pair"><Field label="Asset name"><input name="name" placeholder="Use filename" maxLength={120}/></Field><Field label="Brand"><select name="brand_id" defaultValue={initialBrand}><option value="">Shared library</option>{brands.map(b=><option key={b.id} value={b.id}>{b.name}</option>)}</select></Field></div>
    <Field label="Caption"><textarea name="caption" rows="2" maxLength={2200} placeholder="Approved campaign copy"/></Field>
    <div className="field-pair"><AssetTermsFields editorial={editorial}/></div>
    {error&&<div className="form-error" role="alert">{error}</div>}
    <div className="dialog-actions"><Button type="button" onClick={onClose}>Cancel</Button><Button type="submit" tone="primary" icon={Upload} disabled={busy}>{busy?'Uploading…':'Upload creative'}</Button></div>
  </form>;
}
export function BrandForm({onClose,onSave}){
  const [error,setError]=useState(''),[busy,setBusy]=useState(false);
  return <form className="dialog-body form-grid" onSubmit={async e=>{e.preventDefault();setBusy(true);setError('');try{onSave(await api('/brands','POST',Object.fromEntries(new FormData(e.currentTarget))));}catch(err){setError(err.message);}finally{setBusy(false);}}}>
    <Field label="Brand name"><input name="name" autoFocus required maxLength={100} placeholder="Brand name"/></Field><Field label="Brand guidelines"><textarea name="guidelines" rows={4} maxLength={3000} placeholder="Voice, approved claims and sponsorship requirements"/></Field>
    {error&&<div className="form-error">{error}</div>}<div className="dialog-actions"><Button type="button" onClick={onClose}>Cancel</Button><Button type="submit" tone="primary" disabled={busy}>{busy?'Saving…':'Create brand'}</Button></div>
  </form>;
}
function istDay(timestamp){
  if(!timestamp)return '';
  const parts=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date(timestamp));
  return ['year','month','day'].map(type=>parts.find(part=>part.type===type).value).join('-');
}
function defaultDraft(existing,env){
  if(existing)return {...existing,asset_ids:existing.options.creative_order||existing.assets.map(a=>a.id),budget:existing.budget/100,
    starts:istDay(existing.starts),ends:istDay(existing.ends),options:{...existing.options,production:(existing.options.production||0)/100,reserve:(existing.options.reserve||0)/100,creator_fee:existing.options.creator_fee==null?'':existing.options.creator_fee/100}};
  return {name:'',brand_id:'',objective:OBJECTIVES[0],brief:'',environment:env,audience:{markets:[],languages:[]},options:{publication_type:env==='live'?'unpaid_editorial':'sponsored',product:'',messaging:'',cta:'',landing:'',guidelines:'',prohibited:'',required_disclosure:env==='live'?'':'#ad',production:0,reserve:0},budget:env==='live'?0:200000,currency:'INR',starts:'',ends:'',account_ids:[],asset_ids:[]};
}
function ToggleChoices({options,selected=[],onChange}){
  return <div className="chips">{options.map(option=><button className={selected.includes(option)?'chip chosen':'chip'} type="button" onClick={()=>onChange(selected.includes(option)?selected.filter(s=>s!==option):[...selected,option])} key={option}>{selected.includes(option)&&<Check size={13}/>} {option}</button>)}</div>;
}
export function Builder({env,existing,onDone,onClose}){
  const [draft,set]=useState(()=>defaultDraft(existing,env)),[step,setStep]=useState(0),[query,setQuery]=useState(''),[market,setMarket]=useState(''),[accountPage,setAccountPage]=useState(1),[refresh,tick]=useState(0),[dialog,setDialog]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false),[saved,setSaved]=useState(null),[savedPayload,setSavedPayload]=useState(null);
  const brands=useData('/brands',refresh).data||[], assets=useData('/assets',refresh).data||[], accounts=useData(url('/accounts',draft.environment),refresh).data||[];
  const {data:planned}=useData(saved?'/campaigns/'+saved.id:null,refresh,1000);
  const d=(key,v)=>set(prev=>({...prev,[key]:v}));
  const o=(key,v)=>set(prev=>({...prev,options:{...prev.options,[key]:v}}));
  const a=(key,v)=>set(prev=>({...prev,audience:{...prev.audience,[key]:v}}));
  const changeBrand=id=>set(prev=>({...prev,brand_id:id,asset_ids:[],options:{...prev.options,rights_confirmed:false}}));
  const editorial=draft.options.publication_type==='unpaid_editorial';
  const quick=editorial&&draft.environment==='live';
  const lastStep=quick?4:6;
  const stepNames=quick?[...STEP_NAMES.slice(0,4),'Schedule']:STEP_NAMES;
  function setPublicationType(type){
    set(prev=>({...prev,options:{...prev.options,publication_type:type,editorial_confirmed:false,
      required_disclosure:type==='unpaid_editorial'?'':prev.options.required_disclosure||'#ad',
      ...(type==='unpaid_editorial'&&{creator_fee:0,partnership_required:false,partnership_confirmed:false})}}));
  }
  const brand=brands.find(b=>b.id===draft.brand_id);
  const filtered=accounts.filter(x=>(!market||x.market===market)&&[x.name,x.handle,x.category,x.market].join(' ').toLowerCase().includes(query.toLowerCase()));
  const options=assets.filter(x=>!x.brand_id||x.brand_id===draft.brand_id);
  const selectedAccounts=accounts.filter(x=>draft.account_ids.includes(x.id));
  const selectedAssets=assets.filter(x=>draft.asset_ids.includes(x.id));
  const setSelection=(key,ids)=>set(prev=>({...prev,[key]:ids,options:{...prev.options,[key==='asset_ids'?'rights_confirmed':'editorial_confirmed']:false}}));
  const toggle=(key,id)=>setSelection(key,draft[key].includes(id)?draft[key].filter(s=>s!==id):[...draft[key],id]);
  async function save(plan=false,schedule=false){
    setBusy(true);setError('');
    try{
      const amount=x=>Math.round((Number(x)||0)*100);
      let current=saved;
      // Planning always snapshots the currently edited draft.
      const payload={...draft,budget:amount(draft.budget),options:{...draft.options,production:amount(draft.options.production),reserve:amount(draft.options.reserve),creator_fee:draft.options.creator_fee===undefined||draft.options.creator_fee===''?null:amount(draft.options.creator_fee)}};
      const changed=savedPayload!==JSON.stringify(payload);
      if(current?.state==='Planning'&&planned?.state!=='Awaiting Approval'&&changed)throw Error('Wait for the current plan to finish before saving changes.');
      if(!current || (changed&&(current.state==='Draft'||planned?.state==='Awaiting Approval'))){
        const rid=saved?.id||existing?.id;
        current=await api('/campaigns'+(rid?'/'+rid:''),rid?'PATCH':'POST',payload);
        setSaved(current);
        setSavedPayload(JSON.stringify(payload));
      }
      if(schedule){await api('/campaigns/'+current.id+'/schedule-editorial','POST',{confirm:true});onDone(current.id);}
      else if(plan){await api('/campaigns/'+current.id+'/generate-plan','POST');setSaved({...current,state:'Planning'});tick(i=>i+1);}
      else onDone(current.id);
    }catch(err){setError(err.message);}finally{setBusy(false);}
  }
  function next(e){
    e.preventDefault();
    if(step===0&&(!draft.name.trim()||!draft.brand_id||!draft.brief.trim())){setError('Enter a name, brand and campaign brief.');return;}
    setError('');
    if(step<lastStep)setStep(step+1);
    else save(false,quick);
  }
  return <div className="builder"><aside className="builder-steps"><div className="section-label">CAMPAIGN BUILDER</div>{stepNames.map((name,index)=><button type="button" key={name} onClick={()=>{if(index<=step){setStep(index);setError('');}}} disabled={index>step} className={step===index?'current':step>index?'done':''}><span>{step>index?<Check size={13}/>:index+1}</span>{name}</button>)}</aside>
    <form className="builder-form" onSubmit={next}>
      <div className="builder-heading"><p className="section-label">STEP {step+1} OF {stepNames.length}</p><h3>{stepNames[step]}</h3></div>
      <div className="builder-fields">
        {step===0&&<>
          <Field label="Campaign name"><input required autoFocus value={draft.name} maxLength={100} onChange={e=>d('name',e.target.value)} placeholder="e.g. Carrera India Launch"/></Field>
          <div className="field-pair"><Field label="Brand"><div className="inline"><select required value={draft.brand_id} onChange={e=>changeBrand(e.target.value)}><option value="">Select a brand</option>{brands.map(b=><option key={b.id} value={b.id}>{b.name}</option>)}</select><Button type="button" icon={Plus} onClick={()=>setDialog('brand')}>New</Button></div></Field>
          <Field label="Objective"><select value={draft.objective} onChange={e=>d('objective',e.target.value)}>{OBJECTIVES.map(v=><option key={v}>{v}</option>)}</select></Field></div>
          <Field label="Instagram format"><select value={draft.options.publication_format||'image'} onChange={e=>o('publication_format',e.target.value)}><option value="image">Single image</option><option value="reel">Reel · MP4</option><option value="carousel">Carousel · 2–10 JPEGs</option></select></Field>
          <Field label="Publication type"><select value={draft.options.publication_type||'sponsored'} onChange={e=>setPublicationType(e.target.value)}><option value="sponsored">Sponsored / commercial</option><option value="unpaid_editorial">Unpaid editorial on owned accounts</option></select></Field>
          <Field label="Campaign brief"><textarea required rows={3} value={draft.brief} maxLength={6000} placeholder="Describe the product, campaign goal and what success looks like." onChange={e=>d('brief',e.target.value)}/></Field>
          <details className="details-form"><summary>Messaging and brand requirements</summary><div className="field-pair">{[['product','Product'],['cta','Call to action'],['messaging','Key messaging'],['landing','Landing page'],['guidelines','Brand guidelines'],...(!editorial?[['required_disclosure','Required disclosure']]:[])].map(([key,label])=><Field key={key} label={label}><input value={draft.options[key]||''} onChange={e=>o(key,e.target.value)}/></Field>)}</div><Field label="Prohibited claims (one per line)"><textarea value={draft.options.prohibited||''} onChange={e=>o('prohibited',e.target.value)}/></Field></details>
        </>}
        {step===1&&<>
          <div className="notice"><TriangleAlert size={16}/> Audience preferences guide organic creator matching. They cannot guarantee geographic reach.</div>
          <Field label="Preferred Indian markets"><ToggleChoices options={MARKETS} selected={draft.audience.markets} onChange={v=>a('markets',v)}/></Field>
          <Field label="Languages"><ToggleChoices options={LANGUAGES} selected={draft.audience.languages} onChange={v=>a('languages',v)}/></Field>
          {['countries','states','interests','categories','age_ranges'].map(k=><Field label={k.replace('_',' ')} key={k}><input defaultValue={(draft.audience[k]||[]).join(', ')} onBlur={e=>a(k,e.target.value.split(',').map(x=>x.trim()).filter(Boolean))} placeholder="Comma-separated preferences"/></Field>)}
        </>}
        {step===2&&<>
          <div className="toolbar bare"><SearchBox value={query} onChange={v=>{setQuery(v);setAccountPage(1);}} placeholder="Search authorised accounts…"/><select aria-label="Creator market" value={market} onChange={e=>{setMarket(e.target.value);setAccountPage(1);}}><option value="">All markets</option>{MARKETS.map(m=><option key={m}>{m}</option>)}</select></div>
          <div className="selection-summary"><b>{draft.account_ids.length} selected</b><div><button type="button" className="text-button" onClick={()=>setSelection('account_ids',[...new Set([...draft.account_ids,...filtered.filter(x=>x.status==='Ready').map(x=>x.id)])])}>Select eligible</button><button type="button" className="text-button" onClick={()=>setSelection('account_ids',[])}>Clear</button></div></div>
          <div className="selection-list">{filtered.slice((accountPage-1)*8,accountPage*8).map(x=><label key={x.id} className="selector-row"><input type="checkbox" disabled={x.status!=='Ready'} checked={draft.account_ids.includes(x.id)} onChange={()=>toggle('account_ids',x.id)}/><span><strong>{x.name}</strong><small>@{x.handle} · {x.market}</small></span><Badge>{x.status}</Badge></label>)}{!filtered.length&&<Empty icon={Users} title="No matching accounts"/>}</div>
          <Pager page={accountPage} setPage={setAccountPage} size={8} total={filtered.length}/>
        </>}
        {step===3&&<>
          <div className="inline spread"><span className="muted">Attach publishable media or campaign reference documents.</span><Button type="button" icon={Upload} onClick={()=>setDialog('upload')}>Upload creative</Button></div>
          {draft.options.publication_format==='carousel'&&<p className="muted">Slides use the order shown by the selected item numbers. The first slide’s caption and disclosure apply to the post.</p>}
          <div className="selection-list">{options.map(x=><div key={x.id} className="selector-row"><input type="checkbox" aria-label={'Select '+x.name} checked={draft.asset_ids.includes(x.id)} onChange={()=>toggle('asset_ids',x.id)}/><div className="mini-preview"><AssetPreview asset={x} small/></div><span><strong>{draft.options.publication_format==='carousel'&&draft.asset_ids.includes(x.id)?(draft.asset_ids.indexOf(x.id)+1)+'. ':''}{x.name}</strong><small>{disclosureLabel(x)}</small></span>{x.status==='Draft'&&!quick?<Button type="button" onClick={async()=>{try{await api('/assets/'+x.id+'/approve','POST');tick(i=>i+1);}catch(err){setError(err.message);}}}>Approve</Button>:<Badge>{x.status}</Badge>}</div>)}{!options.length&&<Empty icon={FileImage} title="No creative assets" text="Upload a file to attach it to this campaign."/>}</div>
        </>}
        {step===4&&<>
          {!quick&&<><div className="field-pair"><Field label="Total campaign budget"><input type="number" min="0" step=".01" value={draft.budget} onChange={e=>d('budget',e.target.value)}/></Field><Field label="Currency"><select value={draft.currency} onChange={e=>d('currency',e.target.value)}>{CURRENCIES.map(k=><option key={k}>{k}</option>)}</select></Field></div>
          <div className="field-pair">{[['production','Production costs'],['reserve','Reserved budget']].map(([k,label])=><Field key={k} label={label}><input type="number" min="0" step=".01" value={draft.options[k]??0} onChange={e=>o(k,e.target.value)}/></Field>)}</div></>}
          <div className="field-pair">{[['starts','Start date (IST)'],['ends','End date (IST)']].map(([k,label])=><Field key={k} label={label}><input type="date" value={draft[k]} onChange={e=>d(k,e.target.value)}/></Field>)}</div>
          {!editorial&&<Field label="Creator fee per publication (optional)" help="Defaults to stored network rates for INR campaigns. Enter a fee for other currencies."><input type="number" min="0" step=".01" value={draft.options.creator_fee??''} onChange={e=>o('creator_fee',e.target.value)}/></Field>}
          {!quick&&<Field label="Creator review deadline (IST)"><input type="date" value={draft.options.review_deadline||''} onChange={e=>o('review_deadline',e.target.value)}/></Field>}
          {!quick&&(draft.environment==='live'||editorial)&&<div className="checks stack">
            <label><input type="checkbox" checked={!!draft.options.rights_confirmed} onChange={e=>o('rights_confirmed',e.target.checked)}/> I confirm we hold the rights to publish the attached media.</label>
            {editorial?<label><input type="checkbox" checked={!!draft.options.editorial_confirmed} onChange={e=>o('editorial_confirmed',e.target.checked)}/> I confirm this is unpaid, unsponsored editorial content for accounts we own.</label>:<>
              <label><input type="checkbox" checked={!!draft.options.partnership_required} onChange={e=>o('partnership_required',e.target.checked)}/> Creator-side paid partnership label is required</label>
              {draft.options.partnership_required&&<label><input type="checkbox" checked={!!draft.options.partnership_confirmed} onChange={e=>o('partnership_confirmed',e.target.checked)}/> Required creator-side label setup confirmed</label>}</>}
          </div>}
          {quick?<><Definition entries={[[ 'Instagram accounts',selectedAccounts.map(account=>'@'+account.handle).join(', ')||'–'],['Creative',selectedAssets.map(asset=>asset.name).join(', ')||'–']]}/><p className="muted">Confirm to queue the selected media as owned editorial content. Blank dates use the next available slot.</p></>:<p className="muted">Creator fees are calculated during planning.</p>}
        </>}
        {step===5&&<>
          <p className="muted">Run eligibility, creative, budget and disclosure checks against the selected records.</p>
          {planned?.run&&planned.state!=='Draft'?<PlanSummary run={planned.run} currency={draft.currency}/>:<Definition entries={[[ 'Selected accounts',selectedAccounts.length],['Linked assets',selectedAssets.length],['Budget',money(Number(draft.budget)*100,draft.currency)]]}/>}
          <Button type="button" tone="primary" icon={GitFork} disabled={busy||planned?.state==='Planning'||(saved?.state==='Planning'&&!planned)} onClick={()=>save(true)}>{busy||planned?.state==='Planning'?'Planning…':planned?.run?'Regenerate plan':'Generate plan'}</Button>
        </>}
        {step===6&&<>
          <Definition entries={[[ 'Campaign',draft.name],['Brand',brand?.name],['Objective',draft.objective],['Environment',draft.environment==='simulation'?'Simulation':'Live Instagram'],['Selected accounts',draft.account_ids.length],['Approved creatives',selectedAssets.filter(x=>x.status==='Approved').length],['Budget',money(Number(draft.budget)*100,draft.currency)]]}/>
          {planned?.run&&<PlanSummary run={planned.run} currency={draft.currency}/>}
          <div className="notice"><ShieldCheck size={16}/> Publishing is available after a valid plan and human approval.</div>
        </>}
        {error&&<div role="alert" className="form-error">{error}</div>}
      </div>
      <div className="builder-footer"><Button type="button" icon={ArrowLeft} onClick={()=>step?setStep(step-1):onClose()}>{step?'Back':'Cancel'}</Button><div className="inline">{step>0&&(quick||step<lastStep)&&<Button type="button" disabled={busy} onClick={()=>save()}>{existing?'Save changes':'Save draft'}</Button>}<Button type="submit" tone="primary" disabled={busy}>{step===lastStep?(quick?'Confirm and schedule':saved?'Open campaign':existing?'Save campaign':'Create campaign'):'Continue'} <ArrowRight size={15}/></Button></div></div>
    </form>
    {dialog==='brand'&&<Modal title="Create brand" onClose={()=>setDialog('')}><BrandForm onClose={()=>setDialog('')} onSave={b=>{changeBrand(b.id);setDialog('');tick(i=>i+1);}}/></Modal>}
    {dialog==='upload'&&<Modal title="Upload creative" onClose={()=>setDialog('')}><UploadForm brands={brands} initialBrand={draft.brand_id} onClose={()=>setDialog('')} editorial={editorial} onSave={x=>{setSelection('asset_ids',[...draft.asset_ids,x.id]);setDialog('');tick(i=>i+1);}}/></Modal>}
  </div>;
}

export function PlanSummary({run,currency}){
  const output=run.output||{};
  if(run.status==='Queued')return <div className="notice"><GitFork size={16}/> Waiting for the orchestration worker.</div>;
  return <div className="plan-summary">
    <Definition entries={[[ 'Run',run.id],['Status',<Badge>{run.status}</Badge>],['Proposed publications',output.count],['Committed budget',money(output.committed,currency)],['Remaining budget',money(output.remaining,currency)]]}/>
    {output.blockers?.map(item=><div key={item} className="notice warning"><TriangleAlert size={17}/>{item}</div>)}
    {output.advice&&<p className="muted">{output.advice}</p>}
    {output.model_advice&&<p><strong>{output.model_advice.model}</strong> · {output.model_advice.summary}</p>}
  </div>;
}
export function AgentSteps({run}){
  if(!run?.steps?.length)return <Empty icon={GitFork} title="No specialist decisions yet" text="Generate a plan to see the orchestration results." />;
  return <div className="agent-steps">{run.steps.map((step,i)=><details key={step.agent}><summary><span className="agent-index">{String(i+1).padStart(2,'0')}</span><div><strong>{step.agent}</strong><small>{step.output.summary}</small></div><Badge>{step.status}</Badge><ChevronRight size={15}/></summary><pre>{JSON.stringify(step.output,null,2)}</pre></details>)}</div>;
}
const DETAIL_TABS=['Overview','Strategy','Distribution','Creatives','Schedule','Approvals','Execution','Performance','Activity'];
export function JobRows({jobs,onSelect}){
  return jobs.length?<DataTable columns={['Account','Creative','State','Due (IST)','Attempts',' ']}>{jobs.map(j=><tr key={j.id} className="click-row" onClick={()=>onSelect(j.id)}><td><button className="text-link" onClick={e=>{e.stopPropagation();onSelect(j.id);}}>@{j.handle}</button></td><td>{j.asset}</td><td><Badge>{j.state}</Badge></td><td className="mono">{date(j.due,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'})}</td><td className="mono">{j.attempt}</td><td><ChevronRight size={15}/></td></tr>)}</DataTable>:<Empty title="No publishing jobs" text="Schedule or start an approved campaign."/>;
}
export function CampaignDetail({cid,tab='Overview',refresh,invalidate,toast,onEdit,onJob,onAsset}){
  const {data:cp,error}=useData('/campaigns/'+cid,refresh,1500);
  const stats=useData(tab==='Performance'?'/analytics/campaigns/'+cid:null,refresh,2600).data;
  const [working,setWorking]=useState(false),[confirm,setConfirm]=useState(''),[query,setQuery]=useState(''),[answer,setAnswer]=useState('');
  if(!cp)return <Load error={error}/>;
  const current=cp.state, run=cp.run, pending=cp.approvals.find(a=>a.status==='Pending');
  const ready=run?.status==='Completed'&&!run.output.blockers?.length&&run.output.count;
  const mayEdit=['Draft','Awaiting Approval'].includes(current);
  const quick=cp.environment==='live'&&cp.options.publication_type==='unpaid_editorial';
  const primary=quick&&mayEdit?['schedule-editorial','Confirm and schedule',CalendarDays]:current==='Draft'?['generate-plan','Generate plan',GitFork]:current==='Awaiting Approval'?(pending?['approve','Approve campaign',ShieldCheck]:ready?['request-approval','Request approval',ShieldCheck]:null):current==='Approved'||current==='Scheduled'?['start',cp.environment==='simulation'?'Start simulation':'Start publishing',Radio]:current==='Running'?['pause','Pause campaign',null]:current==='Paused'?['resume','Resume campaign',Radio]:null;
  const done=cp.jobs.filter(j=>j.state==='Verified').length;
  const pct=cp.jobs.length?Math.round(done/cp.jobs.length*100):0;
  async function action(name,data={}){
    if((name==='start'||name==='schedule')&&cp.environment==='live'&&!data.confirm){setConfirm(name);return;}
    setWorking(true);
    try{const next=await api('/campaigns/'+cid+'/'+name,'POST',data);invalidate();setConfirm('');toast(name==='generate-plan'?'Planning run queued.':name==='duplicate'?'Campaign duplicated.':name==='schedule-editorial'?'Campaign scheduled.':'Campaign updated.');
      if(name==='duplicate')go('/campaigns/'+next.id);
      if(name==='archive')go('/campaigns');
      if(name==='generate-plan')go('/campaigns/'+cid+'/Strategy');
    }catch(err){toast(err.message,true);}finally{setWorking(false);}
  }
  const onTab=value=>go('/campaigns/'+cid+(value==='Overview'?'':'/'+value));
  return <>
    <button className="text-button back-link" onClick={()=>go('/campaigns')}><ArrowLeft size={15}/> Campaigns</button>
    <PageHead title={cp.name} description={<span>{cp.brand} <span className="muted">·</span> <span className="mono">{cp.id}</span> <span className="muted">·</span> {cp.environment==='simulation'?'Simulation':'Live Instagram'}</span>} actions={<><Badge>{current}</Badge>{mayEdit&&<Button onClick={()=>onEdit(cp)}>Edit campaign</Button>}{primary&&<Button icon={primary[2]} tone="primary" disabled={working} onClick={()=>action(primary[0],primary[0]==='schedule-editorial'?{confirm:true}:{})}>{primary[1]}</Button>}</>}/>
    <Tabs values={DETAIL_TABS} value={tab} onChange={onTab}/>
    {tab==='Overview'&&<div className="split">
      <Panel title="Campaign brief" subtitle={cp.objective}><div className="panel-body"><p className="brief">{cp.brief}</p><Definition entries={[[ 'Budget',money(cp.budget,cp.currency)],['Publication type',cp.options.publication_type==='unpaid_editorial'?'Unpaid editorial':'Sponsored / commercial'],['Participating accounts',cp.account_ids.length],['Linked creative assets',cp.assets.length],['Publication window',date(cp.starts)+' – '+date(cp.ends)],['Preferred markets',cp.audience.markets?.join(', ')||'Any market']]}/></div></Panel>
      <Panel title="Execution readiness"><div className="panel-body"><div className="readiness"><strong>{pct}%</strong><span>{done} of {cp.jobs.length} jobs verified</span></div><div className="progress"><i style={{width:pct+'%'}}/></div><div className="stack compact-stack">
        {current==='Approved'&&<Button icon={CalendarDays} onClick={()=>action('schedule')}>Schedule publications</Button>}
        <LinkButton icon={Download} href={API+'/analytics/campaigns/'+cid+'/export?format=csv'}>Export campaign CSV</LinkButton>
        <LinkButton href={API+'/analytics/campaigns/'+cid+'/export'} target="_blank" rel="noreferrer">Open campaign report</LinkButton>
        <Button icon={Copy} disabled={working} onClick={()=>action('duplicate')}>Duplicate campaign</Button>
        {['Draft','Cancelled','Completed','Failed'].includes(current)&&<Button disabled={working} onClick={()=>action('archive')}>Archive campaign</Button>}
        {['Draft','Awaiting Approval','Approved','Running','Paused','Scheduled'].includes(current)&&<Button tone="danger" onClick={()=>setConfirm('cancel')}>Cancel campaign</Button>}
      </div></div></Panel>
      <Panel title="Campaign assistant" subtitle="Answers from workspace records" className="full-width"><form className="panel-body inline" onSubmit={async e=>{e.preventDefault();try{setAnswer((await api('/assistant/query','POST',{campaign_id:cid,query})).answer);}catch(err){setAnswer(err.message);}}}><input aria-label="Campaign question" value={query} onChange={e=>setQuery(e.target.value)} required placeholder="How much budget remains?"/><Button type="submit">Ask</Button></form>{answer&&<p className="assistant-answer">{answer}</p>}</Panel>
    </div>}
    {tab==='Strategy'&&<div className="split"><Panel title="Campaign plan" subtitle={run?'Version '+run.version:'Generate a deterministic campaign plan'} action={current==='Awaiting Approval'&&<Button icon={GitFork} disabled={working} onClick={()=>action('generate-plan')}>Regenerate</Button>}><div className="panel-body">{run?<PlanSummary run={run} currency={cp.currency}/>:<Empty icon={GitFork} title="No plan generated"/>}</div></Panel><Panel title="Specialist decisions"><AgentSteps run={run}/></Panel></div>}
    {tab==='Distribution'&&<Panel title="Proposed creative assignments" subtitle={cp.assignments.length+' assignments in the latest plan'}>{cp.assignments.length?<DataTable columns={['Creator','Market','Creative','Format','Compensation']}>{cp.assignments.map(a=><tr key={a.id}><td>@{a.handle}</td><td>{a.market}</td><td>{a.asset}</td><td>{a.format}</td><td className="mono">{money(a.fee,cp.currency)}</td></tr>)}</DataTable>:<Empty title="No assignments" text="Generate a campaign plan to match approved assets and accounts."/>}</Panel>}
    {tab==='Creatives'&&<Panel title="Campaign creatives">{cp.assets.length?<div className="asset-grid panel-body">{cp.assets.map(a=><button className="asset-card" key={a.id} onClick={()=>onAsset(a.id)}><AssetPreview asset={a} small/><div><strong>{a.name}</strong><Badge>{a.status}</Badge></div></button>)}</div>:<Empty title="No creatives attached"/>}</Panel>}
    {tab==='Schedule'&&<PublicationSchedule assignments={cp.assignments} jobs={cp.jobs} onJob={onJob} onAsset={onAsset}/>}
    {tab==='Approvals'&&<Panel title="Approval history">{cp.approvals.length?<DataTable columns={['Request','Status','Requested','Reviewer']}>{cp.approvals.map(a=><tr key={a.id}><td className="mono">{a.id}</td><td><Badge>{a.status}</Badge></td><td>{date(a.created)}</td><td>{a.reviewer||'—'}</td></tr>)}</DataTable>:<Empty icon={ShieldCheck} title="No approval requests" text="Request approval once the plan passes its checks."/>}</Panel>}
    {tab==='Execution'&&<Panel title="Publishing jobs" subtitle={done+' verified'}><JobRows jobs={cp.jobs} onSelect={onJob}/></Panel>}
    {tab==='Performance'&&(stats?<><Chart key={cp.environment} data={stats}/><div className="toolbar report-links"><LinkButton icon={Download} href={API+'/analytics/campaigns/'+cid+'/export?format=csv'}>Export CSV</LinkButton><LinkButton href={API+'/analytics/campaigns/'+cid+'/export'} target="_blank" rel="noreferrer">Open campaign report</LinkButton></div></>:<Load/>)}
    {tab==='Activity'&&<Panel title="Campaign activity"><EventList events={cp.events} limit={70} onSelect={e=>e.job_id&&onJob(e.job_id)}/></Panel>}
    {confirm&&<ConfirmAction kind={confirm} live={cp.environment==='live'} onClose={()=>setConfirm('')} disabled={working} onConfirm={value=>action(confirm,{confirm:value})}/>}
  </>;
}
function ConfirmAction({kind,live,onClose,onConfirm,disabled}){
  const [value,setValue]=useState('');
  const cancellation=kind==='cancel';
  return <Modal title={cancellation?'Cancel this campaign?':'Confirm live publishing'} description={cancellation?'All pending publications will be cancelled.':'Approved content will be sent to the authorised Instagram accounts.'} onClose={onClose}><form className="dialog-body form-grid" onSubmit={e=>{e.preventDefault();onConfirm(value);}}>{live&&!cancellation&&<Field label="Type PUBLISH LIVE to continue"><input autoFocus value={value} onChange={e=>setValue(e.target.value)}/></Field>}<div className="dialog-actions"><Button type="button" onClick={onClose}>Go back</Button><Button type="submit" tone={cancellation?'danger':'primary'} disabled={disabled||(!cancellation&&value!=='PUBLISH LIVE')}>{cancellation?'Cancel campaign':'Confirm live publishing'}</Button></div></form></Modal>;
}
