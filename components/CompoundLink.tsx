"use client";
import {useEffect, useRef, useState, type ReactNode} from 'react';
import {createPortal} from 'react-dom';
import {authHeaders} from '@/lib/billing';
import Molecule, {Geometry} from './Molecule';

type Profile = {svg:string; smiles:string; formula:string; mw:number; logp:number; psa:number; hbd:number; hba:number; rot:number};
type Props = {run:string; uid:string; name:string; savedRecord?:string; children?:ReactNode; details?:ReactNode};

export function RecordLink({uid,kind,children}:{uid:string;kind?:'document'|'assay';children?:ReactNode}){
 const id=uid?.split(':').pop()||'';
 const type=kind || (uid?.startsWith('COMPOUND:')?'compound':/^(TARGET|PROTEIN):/.test(uid)?'target':'');
 let url='';
 if(type&&/^CHEMBL[0-9]+$/.test(id)) url='https://www.ebi.ac.uk/chembl/explore/'+type+'/'+id;
 else if(/^PROTEIN:(UNIPROT:)?([OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9]([A-Z][A-Z0-9]{2}[0-9]){1,2})(-[0-9]+)?$/.test(uid))
   url='https://www.uniprot.org/uniprotkb/'+id+'/entry';
 else if(/^COMPOUND:(PUBCHEM|CID):[0-9]+$/.test(uid)) url='https://pubchem.ncbi.nlm.nih.gov/compound/'+id;
 else if(/^PUBLICATION:EUROPEPMC:PMC[0-9]+$/.test(uid)) url='https://europepmc.org/article/PMC/'+id;
 else if(/^PUBLICATION:OPENALEX:W[0-9]+$/.test(uid)) url='https://openalex.org/'+id;
 else if(/^(PUBLICATION:)?PMID:[0-9]+$/.test(uid)) url='https://pubmed.ncbi.nlm.nih.gov/'+id+'/';
 const label=children||uid;
 return url?<a className="underline" target="_blank" rel="noopener noreferrer" href={url}>{label} ↗</a>:<>{label}</>;
}

export default function CompoundLink(props:Props){
 const [open,show]=useState(false);
 const trigger=useRef<HTMLButtonElement>(null);
 return <>
  <button ref={trigger} type="button" className="compoundLink text-left text-accent underline" aria-haspopup="dialog" onClick={()=>show(true)}>
   {props.children||props.name}
  </button>
  {open&&createPortal(<CompoundDialog {...props} close={()=>{show(false);trigger.current?.focus({preventScroll:true})}}/>,document.body)}
 </>;
}

function CompoundDialog({run,uid,name,details,savedRecord,close}:Props&{close:()=>void}){
 const dialog=useRef<HTMLDialogElement>(null);
 const [mode,change]=useState('2D');
 const [profile,setProfile]=useState<Profile>();
 const [model,setModel]=useState<Geometry>();
 const [error,fail]=useState('');
 useEffect(()=>{
   const el=dialog.current!;
   el.showModal();
   return ()=>el.close();
 },[]);
 useEffect(()=>{
   const ctl=new AbortController();
   const query=new URLSearchParams({uid,three_d:String(mode==='3D')});
   if(savedRecord!==undefined)query.set('saved_record',savedRecord);
   fail('');
   if(mode==='2D'?profile:model)return;
   async function load(){
     const r=await fetch('/api/search/'+encodeURIComponent(run)+'/compound?'+query,{
       headers:await authHeaders(),cache:'no-store',signal:ctl.signal});
     const value=await r.json();
     if(!r.ok)throw Error(typeof value.detail==='string'?value.detail:'Record unavailable');
     if(!ctl.signal.aborted)(mode==='2D'?setProfile:setModel)(value);
   }
   load().catch(e=>{if(!ctl.signal.aborted)fail(String(e.message))});
   return ()=>ctl.abort();
 },[mode,run,uid,savedRecord,profile,model]);
 return <dialog className="labPanel compoundDialog" ref={dialog} aria-label="Compound details" onClose={e=>{if(!e.currentTarget.open)close()}}>
  <div className="flex items-start justify-between gap-2"><h3 className="min-w-0">{name.length>88?uid:name}</h3>
   <button type="button" aria-label="Close compound details" className="shrink-0" onClick={()=>dialog.current?.close()}>Close</button></div>
  {name.length>88&&<details><summary className="cursor-pointer">Full compound name</summary>{name}</details>}
  <p><RecordLink uid={uid}/>{savedRecord!==undefined&&' · Saved measurement '+savedRecord}</p>
  <div className="labTools">{['2D','3D'].map(k=><button key={k} type="button" aria-pressed={mode===k}
    onClick={()=>{if(k!==mode){fail('');change(k)}}}>{k}</button>)}</div>
  <div className="plate">{error?<p role="alert">{error}</p>:mode==='3D'?
   model?<Molecule model={model}/>:<p role="status">Generating coordinates…</p>:
   profile?<img className="molPlate" alt={name+' 2D structure'} src={'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(profile.svg)}/>:<p role="status">Loading structure…</p>}
  </div>
  {profile&&<><p><b>{profile.formula}</b> · MW {profile.mw} Da · cLogP {profile.logp} · TPSA {profile.psa} Å² · HBD {profile.hbd} · HBA {profile.hba} · {profile.rot} rotatable bonds</p>
    <p>RDKit isomeric SMILES · <code className="break-all">{profile.smiles}</code></p></>}
  {details}
 </dialog>
}
