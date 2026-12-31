import React,{useState} from 'react';
import {CircleStop,Trash2} from 'lucide-react';
import {api,Button,Modal} from './common.jsx';

export const cancellable=j=>['Scheduled','Queued','Retry scheduled'].includes(j.state);

export function useSelection(){
  const [ids,setIds]=useState(new Set());
  function toggle(id){
    setIds(prev=>{
      const next=new Set(prev);
      if(next.has(id))next.delete(id);
      else next.add(id);
      return next;
    });
  }
  return {ids,toggle,clear:()=>setIds(new Set()),all:items=>setIds(new Set(items.map(x=>x.id)))};
}

export function BulkActions({campaigns=false,env,items,selection,invalidate,toast,filtered=false,afterChange}){
  const [review,setReview]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const selected=items.filter(x=>selection.ids.has(x.id));
  const all=items.length>0&&selected.length===items.length;
  const noun=campaigns?'campaign':'job';
  const count=n=>n+' '+noun+(n===1?'':'s');
  const jobCount=campaigns&&review?review.reduce((n,c)=>n+c.jobs,0):0;
  function inspect(records){setError('');setReview(records);}
  async function confirm(){
    setBusy(true);setError('');
    try{
      await api(campaigns?'/campaigns/delete':'/jobs/cancel-selected','POST',{
        environment:env,ids:review.map(x=>x.id),confirm:campaigns?'DELETE':'CANCEL',
        ...(campaigns&&{job_count:jobCount})
      });
      selection.clear();setReview(null);afterChange?.();invalidate();
      toast((campaigns?'Deleted ':'Cancelled ')+count(review.length)+'.');
    }catch(err){setError(err.message);}
    finally{setBusy(false);}
  }
  return <>
    {!!items.length&&<div className="bulk-actions">
      <label><input type="checkbox" checked={all} ref={el=>{if(el)el.indeterminate=!all&&selected.length>0;}}
        onChange={()=>all?selection.clear():selection.all(items)}/>Select all {filtered?'matching ':''}({items.length})</label>
      {!!selected.length&&<><span aria-live="polite">{selected.length} selected</span><button className="text-button" onClick={selection.clear}>Clear selection</button></>}
      <div className="push inline">
        {!campaigns&&!filtered&&<Button icon={CircleStop} onClick={()=>inspect(items)}>Clear schedule</Button>}
        <Button icon={campaigns?Trash2:CircleStop} tone="danger" disabled={!selected.length} onClick={()=>inspect(selected)}>
          {campaigns?'Delete selected':'Cancel selected'}</Button>
      </div>
    </div>}
    {review&&<Modal title={(campaigns?'Delete ':'Cancel ')+count(review.length)+'?'} onClose={()=>{if(!busy)setReview(null);}}>
      <div className="dialog-body stack">
        <strong>{env==='live'?'Live workspace':'Simulation workspace'}</strong>
        <p>{campaigns?'Permanently removes these campaigns, all '+jobCount+' publication jobs, scheduled comments and campaign history. Accounts, media and posts already on Instagram stay intact. This cannot be undone.':
          'These scheduled, queued or retrying jobs will be cancelled. Campaigns and delivery history will stay available. Jobs already processing cannot be cancelled here.'}</p>
        <ul className="bulk-review">{review.map(x=><li key={x.id}>{campaigns?x.id+' · '+x.name+' ('+x.state+')':x.campaign_id+' · @'+x.handle+' · '+x.asset}</li>)}</ul>
        {error&&<p role="alert" className="form-error">{error}</p>}
        <div className="dialog-actions"><Button disabled={busy} onClick={()=>setReview(null)}>Go back</Button>
          <Button tone="danger" busy={busy} onClick={confirm}>{campaigns?'Delete permanently':'Cancel jobs'}</Button></div>
      </div>
    </Modal>}
  </>;
}
