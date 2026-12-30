import React,{useEffect,useState} from 'react';
import { Link2, MessageCircle, RefreshCw, Send, Sparkles, Wand2, X } from 'lucide-react';
import { api, Badge, Button, Empty, Field, Load, Modal, PageHead, Panel, relative, Tabs, url, useData } from './common.jsx';

const FLAG_LABEL={none:'',health:'Health question',legal_financial:'Legal / money',complaint:'Complaint',spam:'Spam',hostile:'Hostile',sensitive:'Sensitive'};
const TABS=[['Needs review','review'],['Queued','queued'],['Sent','sent'],['Skipped','skipped']];

function PostCard({post,env,toast,invalidate,onComment,onSimulate}){
  const [instructions,setInstructions]=useState(post.instructions),[cap,setCap]=useState(post.daily_cap);
  async function save(changes,message){
    try{await api('/engagement/posts/'+post.id,'PATCH',changes);invalidate();if(message)toast(message);}catch(err){toast(err.message,true);}
  }
  return <article className="panel engage-post">
    <div className="inline spread"><strong>@{post.handle}</strong><small className="muted">{post.posted?relative(post.posted):''}</small></div>
    <p className="engage-caption">{post.caption||'(no caption)'}</p>
    {post.permalink&&<a className="text-link" href={post.permalink} target="_blank" rel="noreferrer">Open on Instagram</a>}
    <div className="inline"><Badge tone="neutral" dot={false}>{post.pending} to review</Badge><Badge tone="green" dot={false}>{post.sent} sent</Badge>{!post.owned&&<Badge tone="amber" dot={false}>Not your post</Badge>}</div>
    {post.owned&&<>
      <label className="studio-check"><input type="checkbox" checked={post.watched} onChange={e=>save({watched:e.target.checked},e.target.checked?'Watching this post for new comments.':'Stopped watching.')}/><span>Watch for new comments{env==='live'?' (checked every 3 minutes)':''}</span></label>
      <label className="studio-check"><input type="checkbox" checked={post.auto_reply} onChange={e=>save({auto_reply:e.target.checked},e.target.checked?'Auto-reply on: safe replies send without review.':'Auto-reply off.')}/><span>Auto-reply: send Claude's reply without review when the comment isn't flagged</span></label>
      {post.auto_reply&&<div className="form-grid">
        <Field label="Instructions for replies on this post"><textarea rows={2} maxLength={600} value={instructions} onChange={e=>setInstructions(e.target.value)} placeholder="e.g. thank people warmly; point recipe questions to the next post"/></Field>
        <Field label="Auto-replies per day"><input type="number" min={0} max={200} value={cap} onChange={e=>setCap(Number(e.target.value))}/></Field>
        <Button onClick={()=>save({instructions,daily_cap:cap},'Auto-reply settings saved.')}>Save settings</Button></div>}
    </>}
    <div className="inline">
      {env==='live'&&post.owned&&<Button icon={RefreshCw} onClick={async()=>{try{const r=await api('/engagement/posts/'+post.id+'/check','POST');invalidate();toast(r.new_comments+' new comments.');}catch(err){toast(err.message,true);}}}>Check now</Button>}
      {env==='simulation'&&<Button icon={MessageCircle} onClick={()=>onSimulate(post)}>Simulate a comment</Button>}
      <Button icon={Send} onClick={()=>onComment(post)}>Write a comment</Button>
    </div>
  </article>;
}

function Item({item,toast,invalidate}){
  const [message,setMessage]=useState(item.message);
  useEffect(()=>setMessage(item.message),[item.message]);
  const act=async(action,extra={})=>{try{await api('/engagement/items/'+item.id+'/'+action,'POST',extra);invalidate();toast({approve:'Approved. The worker sends it shortly.',skip:'Skipped.',redraft:'Claude is redrafting.'}[action]);}catch(err){toast(err.message,true);}};
  const reviewable=['Pending','Failed'].includes(item.status);
  return <article className="panel engage-item">
    <div className="inline spread"><small className="muted">@{item.handle} · {item.owned?'your post':'another account’s post'} · {relative(item.updated)}</small>
      <span className="inline">{item.flag!=='none'&&<Badge tone="red">{FLAG_LABEL[item.flag]}</Badge>}{item.auto?<Badge tone="blue" dot={false}>Auto</Badge>:null}<Badge>{item.status==='Drafting'?'Drafting':item.status}</Badge></span></div>
    {item.kind==='reply'?<p className="engage-comment"><b>@{item.comment_user}</b> {item.comment_text}</p>:<p className="muted">Top-level comment written by you</p>}
    {item.error&&<div className="notice warning" role="alert">{item.error}</div>}
    {item.status==='Drafting'?<p className="muted"><Sparkles size={14}/> Claude is drafting a reply…</p>:
      reviewable?<textarea rows={2} maxLength={1000} value={message} onChange={e=>setMessage(e.target.value)} aria-label="Reply text"/>:<p>{item.message}</p>}
    {reviewable&&<div className="inline"><Button tone="primary" icon={Send} onClick={()=>act('approve',{message})}>Approve and send</Button>
      {item.kind==='reply'&&<Button icon={Wand2} onClick={()=>act('redraft')}>Redraft</Button>}<Button icon={X} onClick={()=>act('skip')}>Skip</Button></div>}
  </article>;
}

function CommentForm({post,accounts,onClose,onDone}){
  const [message,setMessage]=useState(''),[link,setLink]=useState(''),[account,setAccount]=useState(accounts[0]?.id||''),[confirm,setConfirm]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
  async function submit(e){
    e.preventDefault();setBusy(true);setError('');
    try{
      if(post)await api('/engagement/posts/'+post.id+'/comment','POST',{message,confirm});
      else await api('/engagement/comment-by-link','POST',{account_id:account,url:link,message,confirm});
      onDone();
    }catch(err){setError(err.message);}finally{setBusy(false);}
  }
  return <form className="dialog-body form-grid" onSubmit={submit}>
    {!post&&<><Field label="Comment as"><select value={account} onChange={e=>setAccount(e.target.value)}>{accounts.map(a=><option key={a.id} value={a.id}>@{a.handle}{a.comment_issue?' (cannot comment yet)':''}</option>)}</select></Field>
      <Field label="Post link" help="A public post, e.g. https://www.instagram.com/user/p/CODE/. RELAY comments as the connected account."><input value={link} onChange={e=>setLink(e.target.value)} placeholder="https://www.instagram.com/…/p/…/"/></Field></>}
    <Field label="Comment" help="Written by you and posted as-is. Comments are never generated or sent automatically."><textarea rows={3} maxLength={1000} value={message} onChange={e=>setMessage(e.target.value)}/></Field>
    <label className="studio-check"><input type="checkbox" checked={confirm} onChange={e=>setConfirm(e.target.checked)}/><span>Post this comment publicly from this account.</span></label>
    {error&&<div className="form-error" role="alert">{error}</div>}
    <div className="dialog-actions"><Button type="button" onClick={onClose}>Cancel</Button><Button type="submit" tone="primary" icon={Send} disabled={busy||!confirm||!message.trim()||(!post&&!link)}>Queue comment</Button></div>
  </form>;
}

function SimulateForm({post,onClose,onDone}){
  const [text,setText]=useState('Beautiful'),[username,setUsername]=useState('fictional.fan'),[error,setError]=useState('');
  return <form className="dialog-body form-grid" onSubmit={async e=>{e.preventDefault();try{await api('/engagement/posts/'+post.id+'/simulate','POST',{text,username});onDone();}catch(err){setError(err.message);}}}>
    <Field label="Fictional commenter"><input value={username} onChange={e=>setUsername(e.target.value)}/></Field>
    <Field label="Comment"><textarea rows={2} value={text} onChange={e=>setText(e.target.value)}/></Field>
    {error&&<div className="form-error">{error}</div>}
    <div className="dialog-actions"><Button type="button" onClick={onClose}>Cancel</Button><Button type="submit" tone="primary">Add comment</Button></div>
  </form>;
}

export default function Engagement({env,refresh,invalidate,toast}){
  const accounts=useData(url('/engagement/accounts',env),refresh).data;
  const [account,setAccount]=useState(''),[tab,setTab]=useState('Needs review'),[dialog,setDialog]=useState(null);
  const selected=accounts?.find(a=>a.id===account)||accounts?.[0];
  const posts=useData(selected?url('/engagement/posts?account_id='+selected.id,env):null,refresh,5000).data||[];
  const status=TABS.find(([label])=>label===tab)[1];
  const items=useData(url('/engagement/items?status='+status,env),refresh,3000).data||[];
  if(!accounts)return <Load/>;
  return <>
    <PageHead label="WORKSPACE" title="Engagement" description="Replies to comments on your posts, drafted by Claude in each account's voice. You approve them, or turn on auto-reply per post. Flagged comments always wait for you."
      actions={env==='live'&&<Button icon={Link2} onClick={()=>setDialog({kind:'comment'})}>Comment on a post by link</Button>}/>
    {env==='live'&&<div className="notice section-gap">Live replies and comments are sent only while META_LIVE_ENABLED=1, and never during an emergency stop. Instagram can restrict automated activity. Review replies before sending.</div>}
    {!accounts.length?<Panel><Empty icon={MessageCircle} title="No accounts that can comment" text={env==='live'?'Open Accounts, sync Browserless profiles, then verify the Instagram account.':'Restore fictional authorisations in Settings.'}/></Panel>:<>
    <div className="toolbar section-gap"><Field label="Account"><select value={selected?.id||''} onChange={e=>setAccount(e.target.value)}>{accounts.map(a=><option key={a.id} value={a.id}>@{a.handle}</option>)}</select></Field>
      <Button icon={RefreshCw} onClick={async()=>{try{const r=await api('/engagement/accounts/'+selected.id+'/sync','POST');invalidate();toast(r.synced+' posts loaded.');}catch(err){toast(err.message,true);}}}>Load recent posts</Button></div>
    {selected?.comment_issue&&<div className="notice warning section-gap" role="alert"><span>{selected.comment_issue} Check the login in Browserless, then verify it in Accounts.</span></div>}
    <div className="engage-layout">
      <section className="engage-posts">{!posts.length?<Panel><Empty icon={RefreshCw} title="No posts loaded" text={env==='simulation'?'Publish a simulation campaign for this account, then load its posts.':'Select Load recent posts.'}/></Panel>:
        posts.map(p=><PostCard key={p.id} post={p} env={env} toast={toast} invalidate={invalidate} onComment={post=>setDialog({kind:'comment',post})} onSimulate={post=>setDialog({kind:'simulate',post})}/>)}</section>
      <section className="engage-inbox"><Tabs values={TABS.map(([label])=>label)} value={tab} onChange={setTab}/>
        {!items.length?<Panel><Empty icon={MessageCircle} title="Nothing here"/></Panel>:items.map(i=><Item key={i.id} item={i} toast={toast} invalidate={invalidate}/>)}</section>
    </div></>}
    {dialog?.kind==='comment'&&<Modal title={dialog.post?'Comment on @'+dialog.post.handle+'’s post':'Comment on a post by link'} onClose={()=>setDialog(null)}><CommentForm post={dialog.post} accounts={accounts} onClose={()=>setDialog(null)} onDone={()=>{setDialog(null);invalidate();setTab('Queued');toast('Comment queued. The worker posts it shortly.');}}/></Modal>}
    {dialog?.kind==='simulate'&&<Modal title="Simulate a comment" description="Adds a fictional comment to this simulation post" onClose={()=>setDialog(null)}><SimulateForm post={dialog.post} onClose={()=>setDialog(null)} onDone={()=>{setDialog(null);invalidate();setTab('Needs review');toast('Comment added. Claude drafts a reply next.');}}/></Modal>}
  </>;
}
