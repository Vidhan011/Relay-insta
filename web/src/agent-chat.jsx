import React,{useEffect,useRef,useState} from 'react';
import { Bot, MessageSquare, Paperclip, Plus, Send, Settings2 } from 'lucide-react';
import { api, Badge, Button, Empty, Field, go, Load, Modal, PageHead, Panel, useData } from './common.jsx';

const endpoint='/agent-chat';
const formatTime=value=>value?new Date(value).toLocaleString(undefined,{dateStyle:'medium',timeStyle:'short'}):'';

export default function AgentChat({refresh,invalidate,toast,onAsset}){
  const sessions=useData(endpoint+'/threads',refresh,3000);
  const accountList=useData(endpoint+'/accounts',refresh);
  const assets=useData('/assets',refresh);
  const [selected,select]=useState(''),[message,setMessage]=useState(''),[attachment,attach]=useState('');
  const [saving,setSaving]=useState(false),[profile,setProfile]=useState(null),[uploading,setUploading]=useState(false);
  const [confirming,setConfirming]=useState(null),[actionErrors,setActionErrors]=useState({});
  const id=selected||sessions.data?.items[0]?.id;
  const history=useData(id?endpoint+'/threads/'+id:null,refresh,1600);
  const end=useRef(null);
  const last=history.data?.turns.at(-1);
  const pending=last&&['queued','running'].includes(last.state);

  useEffect(()=>{end.current?.scrollIntoView({block:'end'});},[id,last?.id,last?.state]);

  async function change(path,method,data){
    try{
      const result=await api(path,method,data);
      invalidate();
      if(result.error)toast(result.error,true);
      return result;
    }catch(error){toast(error.message,true);return null;}
  }

  async function newChat(){
    const session=await change(endpoint+'/threads','POST',{});
    if(session){select(session.id);attach('');}
    return session?.id;
  }

  async function send(event){
    event.preventDefault();
    if(!message.trim()||pending||saving||uploading)return;
    setSaving(true);
    try{
      const target=id||await newChat();
      if(!target)return;
      const sent=await change(endpoint+'/threads/'+target,'POST',{message,asset_id:attachment});
      if(sent){setMessage('');attach('');}
    }finally{setSaving(false);}
  }

  async function upload(file){
    if(!file)return;
    setUploading(true);
    try{
      const form=new FormData();
      form.set('file',file);
      form.set('name',file.name.slice(0,110));
      form.set('rights_basis','owned');
      form.set('disclosure_mode','not_applicable');
      const item=await change('/assets/upload','POST',form);
      if(item)attach(item.id);
    }finally{setUploading(false);}
  }

  async function confirm(id){
    setConfirming(id);
    setActionErrors(current=>({...current,[id]:''}));
    try{
      await api(endpoint+'/actions/'+id+'/confirm','POST',{confirm:true});
      invalidate();
    }catch(error){
      setActionErrors(current=>({...current,[id]:error.message}));
    }finally{
      setConfirming(null);
    }
  }

  return <>
    <PageHead title="Agent Chat" description="Prepare and schedule content across your connected Instagram accounts."
      actions={<Button icon={Plus} onClick={newChat}>New chat</Button>}/>
    <div className="relay-chat-layout">
      <div className="relay-chat-sidebar">
        <Panel title="Conversations">
          {!sessions.data?<Load error={sessions.error}/>:sessions.data.items.length?<div className="relay-chat-threads">
            {sessions.data.items.map(session=><button type="button" aria-pressed={id===session.id} key={session.id}
              onClick={()=>{select(session.id);attach('');setMessage('');}}><MessageSquare size={14}/><span>{session.title}</span></button>)}</div>:
            <Empty title="No conversations yet"/>}
        </Panel>
        <Panel title="Instagram accounts">
          {!accountList.data?<Load error={accountList.error}/>:accountList.data.items.length?<div className="relay-chat-threads">
            {accountList.data.items.map(account=><button type="button" key={account.id} onClick={()=>setProfile(account)}>
              <Settings2 size={14}/><span>@{account.handle}<small>{account.persona||'Set persona and cooldowns'}</small></span>
            </button>)}</div>:<Empty title="No connected accounts"/>}
        </Panel>
      </div>
      <Panel title={history.data?.title||'New conversation'} action={<Badge tone="green">Live Instagram</Badge>} className="relay-chat-panel">
        <div className="relay-chat-history" role="log" aria-label="Agent conversation">
          {id&&!history.data?<Load error={history.error}/>:history.data?.turns.length?history.data.turns.map(turn=><div className="relay-chat-turn" key={turn.id}>
            <div className="relay-chat-user">{turn.prompt}</div>
            {turn.asset_id&&<button type="button" className="text-link relay-chat-attachment" onClick={()=>onAsset(turn.asset_id)}>View attached creative</button>}
            <div className="relay-chat-response">
              <div className="relay-chat-agent"><Bot size={17}/><strong>RELAY</strong><Badge>{turn.state}</Badge></div>
              {turn.output?.error?<p role="alert">{turn.output.error}</p>:turn.output?.message?<p>{turn.output.message}</p>:
                <p>{turn.state==='running'?'Preparing your request…':'Waiting for the agent…'}</p>}
              {turn.output?.usage&&<small className="muted">
                {turn.output.usage.model||turn.output.usage.requested_model||'Codex'}
                {turn.output.usage.model_duration_ms!=null?' · '+(turn.output.usage.model_duration_ms/1000).toFixed(1)+' s':''}
                {turn.output.usage.tokens!=null?' · '+turn.output.usage.tokens+' tokens':''}
              </small>}
              {turn.actions.map(action=><ActionCard key={action.id} error={actionErrors[action.id]} {...{action,confirm,confirming,onAsset}}/>)}
            </div>
          </div>):<Empty icon={Bot} title="What would you like to do?" text='Try “Draft a caption for this photo and find the next slot for one of my accounts.”'/>}
          <div ref={end}/>
        </div>
        <form onSubmit={send} className="relay-chat-composer">
          <textarea aria-label="Message to RELAY" placeholder="Ask RELAY to create, edit or schedule a post…" value={message}
            onChange={e=>setMessage(e.target.value)} maxLength={5000} rows={3}/>
          <div className="relay-chat-controls">
            <label className="button relay-chat-upload"><Paperclip size={15}/>{uploading?'Uploading…':'Upload'}
              <input aria-label="Upload a creative" type="file" accept=".jpg,.jpeg,.png,.webp,.mp4,.pdf" disabled={uploading}
                onChange={e=>{upload(e.target.files[0]);e.target.value='';}}/></label>
            <select aria-label="Attach an existing creative" value={attachment} onChange={e=>attach(e.target.value)}>
              <option value="">Attach creative</option>
              {(assets.data||[]).map(asset=><option key={asset.id} value={asset.id}>{asset.name}</option>)}
            </select>
            <Button icon={Send} tone="primary" type="submit" disabled={!message.trim()||saving||pending||uploading}>Send</Button>
          </div>
        </form>
      </Panel>
    </div>
    {profile&&<Modal title={'@'+profile.handle} description="Account persona and Instagram cooldowns" onClose={()=>setProfile(null)}>
      <form className="dialog-body form-grid" onSubmit={async e=>{e.preventDefault();if(await change(endpoint+'/accounts/'+profile.id,'PATCH',profile))setProfile(null);}}>
        {['persona','interests','audience','social_group'].map(key=><Field label={key.replace('_',' ')} key={key}><textarea rows={2} maxLength={600}
          value={profile[key]} onChange={e=>setProfile(current=>({...current,[key]:e.target.value}))}/></Field>)}
        <div className="relay-chat-profile-fields">
          <Field label="Post cooldown (minutes)"><input type="number" min="60" max="10080" required value={profile.post_minutes}
            onChange={e=>setProfile({...profile,post_minutes:Number(e.target.value)})}/></Field>
          <Field label="Reply cooldown (minutes)"><input type="number" min="2" max="5" required value={profile.reply_minutes}
            onChange={e=>setProfile({...profile,reply_minutes:Number(e.target.value)})}/></Field>
        </div>
        <Button type="submit" tone="primary">Save account settings</Button>
      </form>
    </Modal>}
  </>;
}

function ActionCard({action,confirm,confirming,onAsset,error}){
  const post=action.kind==='plan_post';
  const reply=action.kind==='plan_reply';
  const payload=action.payload;
  const result=action.output;
  return <div className="relay-chat-action">
    <div className="relay-chat-agent"><strong>{post?'Instagram post':reply?'Instagram reply':result?.role?result.role+' specialist':action.kind.replaceAll('_',' ')}</strong>
      <Badge>{action.state}</Badge></div>
    {(post||reply)&&payload.handle&&<small className="muted">@{payload.handle}{payload.scheduled?' · '+formatTime(result?.scheduled||payload.scheduled):''}</small>}
    {(payload.caption||payload.text)&&<p>{payload.caption||payload.text}</p>}
    {payload.asset_id&&<Button onClick={()=>onAsset(payload.asset_id)}>View creative</Button>}
    {result?.asset_id&&<Button onClick={()=>onAsset(result.asset_id)}>View {result.name}</Button>}
    {result?.suggestion&&<p>{result.suggestion}</p>}
    {result?.refresh_state&&<p>Inbox refresh {result.refresh_state} for @{result.handle}.</p>}
    {(error||result?.error)&&<p className="form-error" role="alert">{error||result.error}</p>}
    {result?.campaign_id&&<Button onClick={()=>go('/campaigns/'+result.campaign_id)}>View scheduled post</Button>}
    {action.state==='ready'&&<Button tone="primary" disabled={Boolean(confirming)} onClick={()=>confirm(action.id)}>
      {confirming===action.id?'Submitting…':post?'Confirm and schedule':'Confirm and send reply'}
    </Button>}
  </div>;
}
