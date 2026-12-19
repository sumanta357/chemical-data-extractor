'use client';
import {useState,useEffect} from 'react';
import {authHeaders} from '@/lib/billing';

type Row=Record<string,string>;
type Data={rows:Row[],fingerprint:string,notes?:string,saved?:{indices:number[],project:string,notes:string,fingerprint:string}};
async function call(url:string,init:RequestInit={}){
 const r=await fetch('/api/'+url,{...init,cache:'no-store',headers:{...await authHeaders(),'Content-Type':'application/json'}});
 if(!r.ok)throw Error((await r.json().catch(()=>({}))).detail||'Request failed');
 return r;
}
async function excel(id:string){
 const file=await call('shortlists/'+encodeURIComponent(id)+'/excel');
 const link=document.createElement('a');
 link.href=URL.createObjectURL(await file.blob());link.download='shortlist-'+id+'.xlsx';link.click();
 setTimeout(()=>URL.revokeObjectURL(link.href),5000);
}
export function Projects(){
 const [items,set]=useState<{run:string,project:string}[]>([]),[msg,say]=useState('');
 return <details className="mb-3 panel p-3" onToggle={async e=>{
   set([]);if(!e.currentTarget.open)return;
   try{const list=await (await call('shortlists')).json();set(list);say(list.length?'':'No saved projects yet.')}catch(e){say(String(e))}
 }}><summary className="cursor-pointer">Private shortlists · Signed-in researchers</summary>
 <div className="assays">{msg}{items.map(x=><button key={x.run} onClick={()=>excel(x.run).catch(e=>say(String(e)))}>{x.project} · {x.run} ↓ Excel</button>)}</div></details>
}
const fields=['Compound','Target','Organism','Class','Assay','Endpoint','Value','Qualifier','Unit','nM','Caution','Source','Citation'];
export default function Evidence({run}:{run?:string}){
 const [data,set]=useState<Data>(),[msg,say]=useState(''),[chosen,pick]=useState<number[]>([]);
 const [project,name]=useState(''),[notes,note]=useState(''),[saved,mark]=useState(false);
 const [compound,focus]=useState(''),[target,aim]=useState(''),[kind,group]=useState(''),[limit,more]=useState(60);
 useEffect(()=>{let active=true;
 call(run?'search/'+run+'/evidence':'example/tubulin').then(r=>r.json()).then((d:Data)=>{
  if(!active)return;set(d);
  if(d.saved?.fingerprint===d.fingerprint&&d.saved){mark(true);pick(d.saved.indices);name(d.saved.project);note(d.saved.notes)}
  else if(d.saved)say('Files changed. Download the previous snapshot from Private shortlists before saving again.');
 }).catch(e=>{if(active)say(String(e))});return ()=>{active=false}
 },[run]);
 if(!data)return <p role="status">{msg||'Loading evidence…'}</p>;
 const matched=data.rows.map((r,i)=>({r,i})).filter(({r})=>(!compound||compound===r.Compound)&&(!target||target===r.Target+' · '+r.Organism)&&(!kind||kind===r.Class));
 function filter(label:string,value:string,update:(s:string)=>void,get:(r:Row)=>string){
  const options=Array.from(new Set(data!.rows.map(get)));
  return options.length>1&&<label>{label}<select value={value} onChange={e=>{update(e.target.value);more(60)}}><option value="">All · {options.length}</option>{options.map(v=><option key={v}>{v}</option>)}</select></label>
 }
 return <section className="assays">
 <h3>{run?'Assay evidence':'Tubulin · Colchicine site'}</h3>
 {data.notes&&<p>{data.notes}</p>}
 <p>Compare within one assay, target, organism, format and endpoint. Check qualifiers and protocol. No pooled ranking. Missing fields appear as —.</p>
 <small>Concentrations in nM use M × 10⁹, mM × 10⁶, µM × 10³ or pM ÷ 10³. Original values remain alongside. Coverage is limited to retrieved records.</small>
 {filter('Compound',compound,focus,r=>r.Compound)}{filter('Target and organism',target,aim,r=>r.Target+' · '+r.Organism)}{filter('Assay class',kind,group,r=>r.Class)}
 <p>{matched.length} of {data.rows.length} measurements · {chosen.length} selected across filters</p>
 {matched.length===0?<p>No measurements for this selection. Older runs may lack assay metadata.</p>:<div style={{overflow:'auto',maxHeight:470}}>
 <table><thead><tr>{run&&<th>Save</th>}{fields.map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>
 {matched.slice(0,limit).map(({r,i})=><tr key={i}>{run&&<td><input aria-label={'Select measurement '+(i+1)} type="checkbox" checked={chosen.includes(i)} onChange={e=>{mark(false);pick(e.target.checked?[...chosen,i]:chosen.filter(x=>x!==i))}}/></td>}
 {fields.map(k=><td key={k}>{r[k]||'—'}</td>)}</tr>)}</tbody></table></div>}
 {matched.length>limit&&<button onClick={()=>more(limit+60)}>Show more</button>}
 {run?<><label>Project<input value={project} maxLength={120} onChange={e=>{name(e.target.value);mark(false)}}/></label>
 <label>Private notes<textarea value={notes} maxLength={4000} onChange={e=>{note(e.target.value);mark(false)}}/></label>
 <small>One saved selection per run, up to 500 rows. Saving replaces your previous selection for this run. The full workbook is unchanged.</small>
 <button disabled={!chosen.length||chosen.length>500||!project.trim()} onClick={async()=>{
 try{await call('search/'+run+'/shortlist',{method:'PUT',body:JSON.stringify({rows:chosen,project,notes,fingerprint:data.fingerprint})});mark(true);say('Saved privately.')}
 catch(e){say(String(e))}
 }}>Save shortlist</button>
 {saved&&<button onClick={()=>excel(run).catch(e=>say(String(e)))}>Download saved Excel</button>}</>:<a className="download" href="/api/example/tubulin/excel">Download complete example · Excel</a>}
 <p role="status">{msg}</p></section>
}
