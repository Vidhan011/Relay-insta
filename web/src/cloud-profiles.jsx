import React,{useState} from 'react';
import {Cloud,RefreshCw} from 'lucide-react';
import {api,Badge,Button,DataTable,Field,Panel,useData,useRemember,Load} from './common.jsx';

export function CloudProfiles({accounts,invalidate,browserTask,refresh}){
  const saved=useData('/browserless/profiles',refresh);
  const profiles=saved.data?.profiles;
  const [progress,setProgress]=useState('');
  const [busy,setBusy]=useState('');
  const [error,setError]=useState('');
  const [results,setResults]=useState({});
  async function sync(){
    setBusy('sync');
    setError('');
    setResults({});
    try{
      await api('/browserless/sync','POST',{},'Syncing Browserless profiles');
      invalidate();
    }catch(e){setError(e.message);}
    finally{setBusy('');}
  }
  async function verify(items){
    setError('');
    for(const [index,item] of items.entries()){
      setProgress(items.length>1?(index+1)+' of '+items.length:'');
      setBusy(item.id);
      let result;
      try{
        const {handle}=await api('/browserless/verify','POST',{id:item.id},'Verifying '+item.name);
        result={handle};
      }catch(e){
        if(e.status===429||e.status===502||!e.status){
          setError(e.message+' Verification stopped at '+item.name+'.');
          break;
        }
        result={error:e.message};
      }
      setResults(old=>({...old,[item.id]:result}));
      invalidate();
    }
    setBusy('');setProgress('');
  }
  return <Panel title="Browserless profiles" className="section-gap"
    subtitle="Sync lists saved profiles. Verify opens Instagram to confirm the account and link it to Relay."
    action={<Button icon={RefreshCw} disabled={!!busy||!!browserTask} onClick={sync}>{busy==='sync'?'Syncing…':'Sync profiles'}</Button>}>
    {!saved.data&&!saved.error&&<Load label="Loading saved profiles…"/>}
    {saved.data?.synced_at&&<div className="toolbar muted">Last synced {new Date(saved.data.synced_at).toLocaleString()}</div>}
    {(error||saved.error)&&<p role="alert" className="notice warning">{error||saved.error}</p>}
    {profiles?.length===0&&<p className="panel-body">No profiles found for this token. Save a login under Authenticated Profiles in Browserless, then sync again.</p>}
    {!!profiles?.length&&<>
      <div className="toolbar"><Cloud size={16}/><strong>{profiles.length} saved profiles</strong>
        <span className="muted">Verification uses one browser session at a time. Keep this page open.</span>
        <Button disabled={!!busy||!!browserTask} onClick={()=>verify(profiles)}>{progress?'Verifying '+progress:'Verify all'}</Button></div>
      <DataTable columns={['Cloud profile','Instagram','Status','']}>{profiles.map(p=>{
        const account=accounts.find(a=>a.cloud_id===p.id);
        const result=results[p.id];
        const handle=account?.handle||result?.handle;
        const issue=result?.error||account?.refresh_error;
        return <tr key={p.id}><td>{p.name}</td><td>{handle?'@'+handle:'—'}</td>
          <td>{busy===p.id?'Checking…':issue?<span role="alert">{issue}</span>:<Badge>{account?.status||'Unverified'}</Badge>}</td>
          <td><Button disabled={!!busy||!!browserTask} onClick={()=>verify([p])}>Verify</Button></td></tr>;
      })}</DataTable>
    </>}
  </Panel>;
}

export function VoiceForm({account,invalidate,toast}){
  const {data,error}=useData('/studio/profiles');
  const [busy,setBusy]=useState(false);
  const [issue,setIssue]=useState('');
  const [draft,remember]=useRemember('voice:'+account.id,null);
  if(!data)return <Load error={error}/>;
  const voice=data.find(p=>p.account_id===account.id)||data.find(p=>p.handle===account.handle);
  async function save(e){
    e.preventDefault();
    const fields=Object.fromEntries(new FormData(e.currentTarget));
    setBusy(true);setIssue('');
    try{
      await api('/studio/voice','POST',{account_id:account.id,...fields});
      remember(null);invalidate();toast('Voice saved for @'+account.handle);
    }catch(e){setIssue(e.message);}
    finally{setBusy(false);}
  }
  return <form className="stack" onSubmit={save} onChange={e=>remember(Object.fromEntries(new FormData(e.currentTarget)))}>
    <h3>Content Studio voice</h3>
    <Field label="Topic"><input name="niche" required maxLength={200} defaultValue={draft?.niche??voice?.niche}/></Field>
    <Field label="Audience"><input name="audience" required maxLength={600} defaultValue={draft?.audience??voice?.audience}/></Field>
    <Field label="Writing style"><textarea name="voice" required maxLength={1500} defaultValue={draft?.voice??voice?.voice}/></Field>
    {issue&&<p className="form-error" role="alert">{issue}</p>}
    <Button busy={busy}>Save voice</Button>
  </form>;
}
