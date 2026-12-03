import React, {useState} from 'react';
import {Field} from './common.jsx';

export function rightsLabel(asset) {
  if (asset.rights_basis==='owned') return 'Owned media · perpetual';
  if (asset.rights_basis==='licensed') return 'Licensed through '+asset.rights_until+' (IST)';
  return 'Usage rights not specified';
}

export function disclosureLabel(asset) {
  return asset.disclosure_mode==='not_applicable'?'Not applicable · unpaid editorial':asset.disclosure||'Disclosure missing';
}

export function readAssetTerms(form) {
  return Object.fromEntries(['rights_basis','rights_until','disclosure_mode','disclosure'].map(key=>[key,form.get(key)||'']));
}

export function AssetTermsFields({asset,editorial=false}) {
  const [basis,setBasis]=useState(asset?.rights_basis||'unspecified');
  const [mode,setMode]=useState(asset?.disclosure_mode||(editorial?'not_applicable':'required'));
  return <>
    <Field label="Usage rights"><select name="rights_basis" value={basis} onChange={e=>setBasis(e.target.value)}>
      <option value="unspecified">Unspecified</option>
      <option value="owned">Owned media · perpetual</option>
      <option value="licensed">Licensed media · expires</option>
    </select></Field>
    {basis==='licensed'&&<Field label="Usage-rights expiry (IST)"><input name="rights_until" type="date" required defaultValue={asset?.rights_until||''}/></Field>}
    <Field label="Sponsorship disclosure"><select name="disclosure_mode" value={mode} onChange={e=>setMode(e.target.value)}>
      <option value="required">Required · sponsored / commercial</option>
      <option value="not_applicable">Not applicable · unpaid editorial</option>
    </select></Field>
    {mode==='required'&&<Field label="Disclosure text"><input name="disclosure" defaultValue={asset?.disclosure??'#ad'} maxLength={250}/></Field>}
  </>;
}
