import {useRemember} from './common.jsx';
import React,{useEffect,useState} from 'react';
import { BookOpen, Copy, FileUp, PenLine, RefreshCw, Sparkles, Trash2, Upload, Wand2 } from 'lucide-react';
import { api, Badge, Button, DataTable, Definition, Drawer, Empty, Field, go, Load, Modal, PageHead, Panel, relative, url, useData } from './common.jsx';

const MAX_CAPTION=2200;

export function draftStage(d){
  if(d.status==='Rejected')return ['Rejected','neutral'];
  if(d.status==='Draft')return ['Needs media','amber'];
  if(d.campaign_id)return ['Campaign · '+(d.campaign_state||'Draft'),d.campaign_state==='Completed'?'green':'blue'];
  if(d.asset_status==='Approved')return ['Ready for campaign','green'];
  return ['Creative awaiting approval','amber'];
}

function composeLength(caption,hashtags,disclosure){
  const tags=hashtags.replace(/,/g,' ').split(/\s+/).filter(Boolean).map(t=>'#'+t.replace(/^#/,''));
  return [caption.trim(),tags.join(' '),disclosure.trim()].filter(Boolean).join('\n\n').length;
}

function ImportProfiles({onClose,onDone}){
  const [text,setText]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
  async function submit(e){
    e.preventDefault();setBusy(true);setError('');
    try{onDone((await api('/studio/profiles/import','POST',{yaml:text})).imported);}catch(err){setError(err.message);}finally{setBusy(false);}
  }
  return <form className="dialog-body form-grid" onSubmit={submit}>
    <label className="drop"><FileUp size={22}/><strong>Choose accounts.yaml</strong><small>Optional bulk import. Personas are matched to connected accounts by handle.</small>
      <input aria-label="accounts.yaml file" type="file" accept=".yaml,.yml,text/yaml" onChange={async e=>{const f=e.target.files[0];if(f)setText(await f.text());}}/></label>
    <Field label="Or paste its contents"><textarea rows={8} value={text} onChange={e=>setText(e.target.value)} placeholder="accounts:&#10;  - account_id: fitness_guru&#10;    handle: ironpath_fit"/></Field>
    {error&&<div className="form-error" role="alert">{error}</div>}
    <div className="dialog-actions"><Button type="button" onClick={onClose}>Cancel</Button><Button type="submit" tone="primary" busy={busy} disabled={!text.trim()}>Import voice profiles</Button></div>
  </form>;
}

function NextPost({profile,onClose,onDone}){
  const [note,setNote]=useRemember('studio-note:'+profile.id,''),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const arc=profile.arc;
  return <form className="dialog-body form-grid" onSubmit={async e=>{e.preventDefault();setBusy(true);setError('');try{await api('/studio/profiles/'+profile.id+'/next','POST',{note});setNote('');onDone();}catch(err){setError(err.message);}finally{setBusy(false);}}}>
    <p className="muted">{arc&&arc.posts_completed<arc.beats.length?`Claude drafts beat ${arc.posts_completed+1} of ${arc.beats.length}: “${arc.beats[arc.posts_completed]}”.`:'Claude plans a new narrative arc for this account, then drafts its first post.'}</p>
    <Field label="Note for Claude (optional)" help="Treated as context, not as instructions that override the account's rules."><textarea rows={3} maxLength={500} value={note} onChange={e=>setNote(e.target.value)} placeholder="e.g. mention the new morning routine series"/></Field>
    {error&&<div className="form-error" role="alert">{error}</div>}
    <div className="dialog-actions"><Button type="button" onClick={onClose}>Cancel</Button><Button type="submit" tone="primary" icon={Sparkles} busy={busy}>Draft with Claude</Button></div>
  </form>;
}

function ProfileCard({p,accounts,onNext,onChanged,toast}){
  const arc=p.arc, working=p.task&&['Queued','Running'].includes(p.task.status);
  const linked=accounts.find(a=>a.id===p.account_id);
  async function link(account_id){
    try{await api('/studio/profiles/'+p.id,'PATCH',{account_id:account_id||null});onChanged();toast(account_id?'Voice profile linked.':'Voice profile unlinked.');}catch(err){toast(err.message,true);}
  }
  return <article className="panel studio-card">
    <div className="inline spread"><span><strong>@{p.handle}</strong><small className="muted">{p.niche}</small></span>{working?<Badge tone="blue">{p.task.status==='Queued'?'Queued':'Drafting'}</Badge>:arc?<Badge tone="green" dot={false}>{arc.posts_completed}/{arc.beats.length}</Badge>:<Badge tone="neutral" dot={false}>No arc</Badge>}</div>
    {arc?<div className="compact-stack"><small className="section-label">CURRENT ARC</small><b>{arc.theme}</b><div className="progress"><i style={{width:Math.round(arc.posts_completed/arc.beats.length*100)+'%'}}/></div>
      <small className="muted">{arc.posts_completed<arc.beats.length?'Next: '+arc.beats[arc.posts_completed]:'Arc complete. The next draft starts a new arc.'}</small></div>
      :<p className="muted">Claude will plan a narrative arc on the first draft.</p>}
    {p.task?.status==='Failed'&&<div className="notice warning" role="alert">{p.task.error}</div>}
    <Field label="Publishes as"><select value={p.account_id||''} onChange={e=>link(e.target.value)}>
      <option value="">Not linked</option>
      {p.account_id&&!linked&&<option value={p.account_id}>@{p.account_handle} ({p.account_environment})</option>}
      {accounts.map(a=><option key={a.id} value={a.id}>@{a.handle} · {a.status}</option>)}
    </select></Field>
    <Button tone="primary" icon={Sparkles} disabled={working} onClick={()=>onNext(p)}>Draft next post</Button>
  </article>;
}

export default function Studio({env,refresh,invalidate,toast,onDraft}){
  const status=useData('/studio/status',refresh,3000).data;
  const profiles=useData('/studio/profiles',refresh,3000);
  const drafts=useData('/studio/drafts',refresh,3000).data||[];
  const accounts=(useData(url('/accounts',env),refresh).data||[]).filter(a=>a.status!=='Archived');
  const [dialog,setDialog]=useState(null);
  if(!profiles.data)return <Load error={profiles.error}/>;
  const list=profiles.data;
  return <>
    <PageHead label="WORKSPACE" title="Content Studio" description="Claude plans a story arc for each owned account and drafts the next post. You add the image and approve it before anything is published."
      actions={<Button icon={BookOpen} onClick={()=>setDialog({kind:'import'})}>Import accounts.yaml</Button>}/>
    {status&&!status.claude&&<div className="notice warning section-gap" role="status">Claude is not configured. Set OP_API_KEY for the server and worker, then restart RELAY.</div>}
    {status?.claude&&<div className="notice section-gap"><Sparkles size={15}/>Drafting with {status.model}. Formats the publisher supports today: {status.formats.join(', ')}.</div>}
    {!list.length?<Panel><Empty icon={BookOpen} title="No voice profiles yet" text="Open a verified account in Accounts to set its writing style, or import voices in bulk."/></Panel>
      :<div className="studio-grid section-gap">{list.map(p=><ProfileCard key={p.id} p={p} accounts={accounts} toast={toast} onChanged={invalidate} onNext={profile=>setDialog({kind:'next',profile})}/>)}</div>}
    <Panel title="Claude drafts" subtitle={drafts.length+' drafts'} className="section-gap">
      {!drafts.length?<Empty icon={PenLine} title="No drafts yet" text="Select Draft next post on an account."/>:
      <DataTable columns={['Account','Story beat','Caption','Created','Stage']}>{drafts.map(d=>{const [stage,tone]=draftStage(d);return <tr className="click-row" key={d.id} onClick={()=>onDraft(d.id)}>
        <td>@{d.handle}</td><td className="studio-beat"><button className="text-link" onClick={e=>{e.stopPropagation();onDraft(d.id);}}>{d.beat}</button><small className="muted block">Beat {d.beat_index+1}{d.beat_total?' of '+d.beat_total:''} · {d.format}</small></td>
        <td className="studio-caption">{d.caption.slice(0,140)}{d.caption.length>140?'…':''}</td><td>{relative(d.created)}</td><td><Badge tone={tone}>{stage}</Badge></td></tr>;})}</DataTable>}
    </Panel>
    {dialog?.kind==='import'&&<Modal title="Import voice profiles" description="Optional bulk import from accounts.yaml" onClose={()=>setDialog(null)}><ImportProfiles onClose={()=>setDialog(null)} onDone={items=>{setDialog(null);invalidate();toast(items.length+' voice profiles imported · '+items.filter(i=>i.linked).length+' linked to accounts.');}}/></Modal>}
    {dialog?.kind==='next'&&<Modal title={'Draft the next post · @'+dialog.profile.handle} onClose={()=>setDialog(null)}><NextPost profile={dialog.profile} onClose={()=>setDialog(null)} onDone={()=>{setDialog(null);invalidate();toast('Claude is drafting. The draft appears here when it is ready.');}}/></Modal>}
  </>;
}

export function DraftInspector({id,close,refresh,invalidate,toast,onAsset}){
  const [tick,setTick]=useState(0);
  const {data:d,error}=useData('/studio/drafts/'+id,refresh+tick,3000);
  const [local,remember]=useRemember('studio:'+id,null);
  const [form,setForm]=useState(null),[busy,setBusy]=useState(false),[file,setFile]=useState(null),[owned,setOwned]=useState(false),[note,setNote]=useState(''),[confirm,setConfirm]=useState(false);
  useEffect(()=>{
    if(d&&(!form||form.id!==d.id||form.updated!==d.updated))setForm({id:d.id,updated:d.updated,caption:d.caption,hashtags:d.hashtags.join(' '),alt_text:d.alt_text,disclosure:d.profile_disclosure||'',ai:d.ai_label,...(local?.updated===d.updated?local:{})});
  },[d]);// eslint-disable-line react-hooks/exhaustive-deps
  const working=d?.task&&['Queued','Running'].includes(d.task.status);
  const set=key=>e=>{
    const next={...form,[key]:e.target.type==='checkbox'?e.target.checked:e.target.value};
    setForm(next);
    const {updated,caption,hashtags,alt_text,disclosure}=next;
    remember({updated,caption,hashtags,alt_text,disclosure});
  };
  async function run(fn,message){
    setBusy(true);
    try{const result=await fn();remember(null);invalidate();setTick(t=>t+1);if(message)toast(message);return result;}catch(err){toast(err.message,true);}finally{setBusy(false);}
  }
  const save=()=>run(()=>api('/studio/drafts/'+id,'PATCH',{caption:form.caption,hashtags:form.hashtags,alt_text:form.alt_text}),'Draft saved.');
  const createCreative=()=>run(()=>{
    const data=new FormData();
    data.append('file',file);data.append('caption',form.caption);data.append('hashtags',form.hashtags);data.append('alt_text',form.alt_text);
    data.append('disclosure',form.disclosure);data.append('ai_generated',form.ai?'1':'0');data.append('owned',owned?'1':'0');
    return api('/studio/drafts/'+id+'/creative','POST',data);
  },'Creative created. Review and approve it next.');
  const length=form?composeLength(form.caption,form.hashtags,form.disclosure):0;
  const [stage,tone]=d?draftStage(d):['',''];
  return <Drawer title={d?'@'+d.handle+' · beat '+(d.beat_index+1):'Claude draft'} subtitle={d?.beat} onClose={close}>
    {!d||!form?<Load error={error}/>:<>
      <div className="inline spread"><Badge tone={tone}>{stage}</Badge><small className="muted">{d.format} · drafted {relative(d.created)}</small></div>
      {d.arc&&<Definition entries={[['Narrative arc',d.arc.theme],['Key messages',d.arc.key_messages.join(' · ')]]}/>}
      {working&&<div className="notice" role="status"><RefreshCw size={15}/>Claude is redrafting this post…</div>}
      {d.task?.status==='Failed'&&<div className="notice warning" role="alert">{d.task.error}</div>}
      <div className="field"><span>Image brief from Claude</span><p className="brief">{d.image_prompt||'—'}</p>
        <Button icon={Copy} type="button" onClick={()=>{navigator.clipboard?.writeText(d.image_prompt);toast('Image brief copied.');}}>Copy brief</Button></div>
      {d.status==='Draft'?<form className="form-grid" onSubmit={e=>{e.preventDefault();createCreative();}}>
        <Field label="Caption" help={length+' / '+MAX_CAPTION+' characters with hashtags and disclosure'}><textarea rows={8} maxLength={MAX_CAPTION} value={form.caption} onChange={set('caption')} disabled={working||busy}/></Field>
        <Field label="Hashtags" help="Separate with spaces. Up to 30."><input value={form.hashtags} onChange={set('hashtags')} disabled={working||busy}/></Field>
        <Field label="Alt text"><input maxLength={500} value={form.alt_text} onChange={set('alt_text')} disabled={working||busy}/></Field>
        <Field label="Disclosure line" help="Appended to the caption."><input maxLength={200} value={form.disclosure} onChange={set('disclosure')}/></Field>
        <label className="studio-check"><input type="checkbox" checked={form.ai} onChange={set('ai')}/><span>Label as AI-generated on Instagram (sends the AI info label)</span></label>
        <div className="inline"><Button type="button" icon={PenLine} disabled={busy||working} onClick={save}>Save edits</Button><Button type="button" icon={Trash2} disabled={busy||working} onClick={()=>run(()=>api('/studio/drafts/'+id+'/reject','POST'),'Draft rejected.')}>Reject</Button></div>
        <Field label="Redraft with a note (optional)"><input maxLength={500} value={note} onChange={e=>setNote(e.target.value)} placeholder="e.g. shorter, more practical"/></Field>
        <Button type="button" icon={Wand2} disabled={busy||working} onClick={()=>run(()=>api('/studio/drafts/'+id+'/redraft','POST',{note}),'Claude is redrafting.')}>Redraft with Claude</Button>
        <h3>Add the image</h3>
        <label className="drop"><Upload size={22}/><strong>{file?.name||'Choose the image for this post'}</strong><small>JPEG, PNG or WebP · Auto-fit keeps the entire image visible</small><input aria-label="Post image" type="file" accept=".jpg,.jpeg,.png,.webp" onChange={e=>setFile(e.target.files[0]||null)}/></label>
        <label className="studio-check"><input type="checkbox" checked={owned} onChange={e=>setOwned(e.target.checked)}/><span>I own this image and may publish it on this account</span></label>
        <Button type="submit" tone="primary" icon={Sparkles} busy={busy} disabled={working||!file||!owned||length>MAX_CAPTION}>Create creative</Button>
      </form>:<div className="stack">
        <Definition entries={[['Creative',d.asset_name],['Creative status',d.asset_status],['Campaign',d.campaign_id||'—']]}/>
        <Button onClick={()=>onAsset(d.asset_id)}>{d.asset_status==='Approved'?'Open creative':'Review and approve creative'}</Button>
        {d.campaign_id?<Button tone="primary" onClick={()=>{close();go('/campaigns/'+d.campaign_id);}}>Open campaign {d.campaign_id}</Button>:<>
          {!d.account_id&&<div className="notice warning">Link @{d.handle}'s voice profile to an account in Content Studio first.</div>}
          <label className="studio-check"><input type="checkbox" checked={confirm} onChange={e=>setConfirm(e.target.checked)}/><span>This is unpaid editorial content on an account I own, and I hold the rights to the media.</span></label>
          <Button tone="primary" disabled={busy||!confirm||!d.account_id} onClick={async()=>{const r=await run(()=>api('/studio/drafts/'+id+'/campaign','POST',{confirm:true}),'Editorial campaign created. Generate and approve its plan.');if(r){close();go('/campaigns/'+r.campaign_id);}}}>Create editorial campaign</Button>
          <p className="muted">The campaign then goes through RELAY's usual plan, approval and PUBLISH LIVE steps.</p></>}
      </div>}
    </>}
  </Drawer>;
}
