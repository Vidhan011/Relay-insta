import React,{useState} from 'react';
import {Cloud,RefreshCw} from 'lucide-react';
import {api,Badge,Button,DataTable,Field,Panel,useData,Load} from './common.jsx';

export function CloudProfiles({accounts,invalidate}){
  const [profiles,setProfiles]=useState(null);
  const [busy,setBusy]=useState('');
  const [error,setError]=useState('');
  const [results,setResults]=useState({});
  async function sync(){
    setBusy('sync');
    setError('');
    setResults({});
    try{
      const data=await api('/browserless/sync','POST');
      setProfiles(data.profiles);
      invalidate();
    }catch(e){setError(e.message);setProfiles(null);}
    finally{setBusy('');}
  }
  async function verify(items){
    for(const item of items){
      setBusy(item.id);
      let result;
      try{
        const {handle}=await api('/browserless/verify','POST',{id:item.id});
        result={handle};
      }catch(e){result={error:e.message};}
      setResults(old=>({...old,[item.id]:result}));
      invalidate();
    }
    setBusy('');
  }
  return <Panel title="Browserless profiles" className="section-gap"
    subtitle="Sync lists saved profiles. Verify opens Instagram to confirm the account and link it to Relay."
    action={<Button icon={RefreshCw} disabled={!!busy} onClick={sync}>{busy==='sync'?'Syncing…':'Sync profiles'}</Button>}>
    {error&&<p role="alert" className="notice warning">{error}</p>}
    {profiles?.length===0&&<p className="panel-body">No profiles found for this token. Save a login under Authenticated Profiles in Browserless, then sync again.</p>}
    {!!profiles?.length&&<>
      <div className="toolbar"><Cloud size={16}/><strong>{profiles.length} saved profiles</strong>
        <span className="muted">Verification uses one browser session at a time. Keep this page open.</span>
        <Button disabled={!!busy} onClick={()=>verify(profiles)}>Verify all</Button></div>
      <DataTable columns={['Cloud profile','Instagram','Status','']}>{profiles.map(p=>{
        const account=accounts.find(a=>a.cloud_id===p.id);
        const result=results[p.id];
        const handle=account?.handle||result?.handle;
        const issue=result?.error||account?.refresh_error;
        return <tr key={p.id}><td>{p.name}</td><td>{handle?'@'+handle:'—'}</td>
          <td>{busy===p.id?'Checking…':issue?<span role="alert">{issue}</span>:<Badge>{account?.status||'Unverified'}</Badge>}</td>
          <td><Button disabled={!!busy} onClick={()=>verify([p])}>Verify</Button></td></tr>;
      })}</DataTable>
    </>}
  </Panel>;
}

export function VoiceForm({account,invalidate,toast}){
  const {data,error}=useData('/studio/profiles');
  const [busy,setBusy]=useState(false);
  const [issue,setIssue]=useState('');
  if(!data)return <Load error={error}/>;
  const voice=data.find(p=>p.account_id===account.id)||data.find(p=>p.handle===account.handle);
  async function save(e){
    e.preventDefault();
    const fields=Object.fromEntries(new FormData(e.currentTarget));
    setBusy(true);setIssue('');
    try{
      await api('/studio/voice','POST',{account_id:account.id,...fields});
      invalidate();toast('Voice saved for @'+account.handle);
    }catch(e){setIssue(e.message);}
    finally{setBusy(false);}
  }
  return <form className="stack" onSubmit={save}>
    <h3>Content Studio voice</h3>
    <Field label="Topic"><input name="niche" required maxLength={200} defaultValue={voice?.niche}/></Field>
    <Field label="Audience"><input name="audience" required maxLength={600} defaultValue={voice?.audience}/></Field>
    <Field label="Writing style"><textarea name="voice" required maxLength={1500} defaultValue={voice?.voice}/></Field>
    {issue&&<p className="form-error" role="alert">{issue}</p>}
    <Button disabled={busy}>Save voice</Button>
  </form>;
}
