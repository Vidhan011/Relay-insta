import {useRemember} from './common.jsx';
import React,{useState} from 'react';
import { Archive, Copy, Download, FileImage, LayoutGrid, List, Pencil, Scan, ShieldCheck, Upload } from 'lucide-react';
import { API, api, Badge, Button, DataTable, Definition, Drawer, Empty, Field, LinkButton, Load, Modal, PageHead, Panel, SearchBox, useData } from './common.jsx';
import { AssetPreview, UploadForm } from './campaigns.jsx';
import {AssetTermsFields,disclosureLabel,readAssetTerms,rightsLabel} from './asset-terms.jsx';

export default function Creative({refresh,invalidate,toast,onAsset}){
  const {data,error}=useData('/assets',refresh);
  const brands=useData('/brands',refresh).data||[];
  const [layout,setLayout]=useRemember('media:layout','grid'),[search,setSearch]=useState(''),[type,setType]=useRemember('media:type',''),[upload,setUpload]=useState(false);
  if(!data)return <Load error={error}/>;
  const items=data.filter(a=>(!type||a.media_type.startsWith(type))&&[a.name,a.brand,a.media_type,a.caption].join(' ').toLowerCase().includes(search.toLowerCase()));
  return <>
    <PageHead title="Media Library" description="Manage campaign media, content versions, rights and approvals." actions={<Button tone="primary" icon={Upload} onClick={()=>setUpload(true)}>Upload creative</Button>}/>
    <Panel title="Asset library" subtitle={items.length+' assets'}>
      <div className="toolbar"><SearchBox value={search} onChange={setSearch} placeholder="Search creative assets…"/>
      <select value={type} aria-label="Asset type" onChange={e=>setType(e.target.value)}><option value="">All asset types</option><option value="image/">Images</option><option value="video/">Videos</option><option value="application/">Documents</option></select>
      <div className="inline push"><Button aria-label="Grid view" tone={layout==='grid'?'active':''} icon={LayoutGrid} onClick={()=>setLayout('grid')}/><Button aria-label="Table view" tone={layout==='list'?'active':''} icon={List} onClick={()=>setLayout('list')}/></div></div>
      {!items.length?<Empty icon={FileImage} title="No assets here" text="Upload your first creative or adjust the filters."/>:layout==='grid'?<div className="asset-grid panel-body">{items.map(a=><button className="asset-card" key={a.id} onClick={()=>onAsset(a.id)}><AssetPreview asset={a} small/><div><span><strong>{a.name}</strong><small>{a.brand||'Shared library'}</small></span><Badge>{a.status}</Badge></div></button>)}</div>:<DataTable columns={['Asset','Brand','Media type','Status']}>{items.map(a=><tr className="click-row" onClick={()=>onAsset(a.id)} key={a.id}><td><button className="text-link" onClick={e=>{e.stopPropagation();onAsset(a.id);}}>{a.name}</button></td><td>{a.brand||'Shared'}</td><td className="mono">{a.media_type}</td><td><Badge>{a.status}</Badge></td></tr>)}</DataTable>}
    </Panel>
    {upload&&<Modal title="Upload creative" onClose={()=>setUpload(false)}><UploadForm brands={brands} onClose={()=>setUpload(false)} onSave={item=>{setUpload(false);invalidate();onAsset(item.id);toast('Creative uploaded. Review and approve it for publishing.');}}/></Modal>}
  </>;
}

export function AssetInspector({id,close,refresh,invalidate,toast,onAsset}){
  const {data:asset,error}=useData('/assets/'+id,refresh);
  const [aspect,setAspect]=useState('auto'),[busy,setBusy]=useState(false),[version,setVersion]=useState(false),[editing,setEditing]=useState(false),[termsError,setTermsError]=useState('');
  async function change(action,data={}){
    setBusy(true);
    try{const result=await api('/assets/'+id+'/'+action,'POST',data);invalidate();toast(action==='approve'?'Creative approved.':action==='archive'?'Creative archived.':'Draft creative version created.');if(action==='archive')close();else if(result.id!==id)onAsset(result.id);setVersion(false);}catch(err){toast(err.message,true);}finally{setBusy(false);}
  }
  async function saveTerms(event){
    event.preventDefault();
    setBusy(true);
    setTermsError('');
    try {
      const updated=await api('/assets/'+id,'PATCH',readAssetTerms(new FormData(event.currentTarget)));
      invalidate();
      setEditing(false);
      toast(updated.status==='Draft'?'Terms saved. Review and approve the updated creative.':'Creative terms saved.');
    } catch(err) {
      setTermsError(err.message);
    } finally {
      setBusy(false);
    }
  }
  return <Drawer title={asset?.name||'Creative asset'} subtitle={asset?.id} onClose={close}>
    {!asset?<Load error={error}/>:<>
      <div className="inspector-preview"><AssetPreview asset={asset}/></div>
      <div className="inline spread"><Badge>{asset.status}</Badge><LinkButton icon={Download} href={API+'/assets/'+id+'/file?download=1'}>Download</LinkButton></div>
      <Definition entries={[[ 'Media type',asset.media_type],['Dimensions',asset.width?asset.width+' × '+asset.height:'—'],['Disclosure',disclosureLabel(asset)],['Usage rights',rightsLabel(asset)],['Caption',asset.caption||'—'],['Linked campaigns',asset.assignments.map(a=>a.name).join(', ')||'—']]}/>
      {asset.status!=='Archived'&&<Button icon={Pencil} onClick={()=>{setTermsError('');setEditing(true);}}>Edit rights & disclosure</Button>}
      {asset.status==='Draft'&&<Button tone="primary" icon={ShieldCheck} onClick={()=>change('approve')} disabled={busy}>Approve creative</Button>}
      <h3>Versions</h3><div className="stack">{asset.versions.map(a=><button key={a.id} className="item-button" onClick={()=>onAsset(a.id)}><span>{a.name}</span><Badge>{a.status}</Badge></button>)}</div>
      {asset.media_type.startsWith('image/')&&<><h3>Fit image to canvas</h3><p className="muted">Auto-fit keeps the entire image and adds matching borders where needed. Review the new JPEG before approving it.</p><div className="inline"><select aria-label="Output aspect ratio" value={aspect} onChange={e=>setAspect(e.target.value)}><option value="auto">Auto-fit for Instagram</option>{['9:16','4:5','1:1','16:9'].map(r=><option key={r}>{r}</option>)}</select><Button icon={Scan} disabled={busy} onClick={()=>change('transform',{aspect})}>Create preview version</Button></div></>}
      <div className="inline"><Button icon={Copy} onClick={()=>setVersion(true)}>Edit caption in new version</Button><Button icon={Archive} onClick={()=>change('archive')} disabled={busy}>Archive</Button></div>
      {editing&&<Modal title="Edit rights & disclosure" onClose={()=>setEditing(false)}><form className="dialog-body form-grid" onSubmit={saveTerms}>
        <AssetTermsFields asset={asset}/>
        {asset.status==='Approved'&&<p className="muted">Changing these terms returns the creative to Draft for a fresh approval and invalidates linked draft plans.</p>}
        {termsError&&<div className="form-error" role="alert">{termsError}</div>}
        <div className="dialog-actions"><Button type="button" onClick={()=>setEditing(false)}>Cancel</Button><Button type="submit" tone="primary" busy={busy}>Save terms</Button></div>
      </form></Modal>}
      {version&&<Modal title="Create creative version" onClose={()=>setVersion(false)}><form className="dialog-body form-grid" onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);change('versions',{...Object.fromEntries(f),...readAssetTerms(f)});}}>
        <Field label="Name"><input maxLength={120} required name="name" defaultValue={asset.name.slice(0,108)+' · New version'}/></Field><Field label="Caption"><textarea name="caption" defaultValue={asset.caption} rows={4}/></Field><AssetTermsFields asset={asset}/><div className="dialog-actions"><Button type="submit" tone="primary" disabled={busy}>Save as draft</Button></div></form></Modal>}
    </>}
  </Drawer>;
}
