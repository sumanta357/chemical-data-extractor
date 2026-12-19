'use client';
import {useState,useEffect} from 'react';
import {authHeaders} from '@/lib/billing';

type Row=Record<string,string>;
type Data={excluded?:number,coverage?:string[],rows:Row[],fingerprint:string,notes?:string,saved?:{indices:number[],project:string,notes:string,fingerprint:string}};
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
 const [assay,choose]=useState(''),[endpoint,measure]=useState(''),[only,subset]=useState(false);
 const [compound,focus]=useState(''),[target,aim]=useState(''),[kind,group]=useState(''),[limit,more]=useState(60);
 useEffect(()=>{let active=true;
 call(run?'search/'+run+'/evidence':'example/tubulin').then(r=>r.json()).then((d:Data)=>{
  if(!active)return;set(d);
  if(d.saved?.fingerprint===d.fingerprint&&d.saved){mark(true);pick(d.saved.indices);name(d.saved.project);note(d.saved.notes)}
  else if(d.saved)say('Files changed. Download the previous snapshot from Private shortlists before saving again.');
 }).catch(e=>{if(active)say(String(e))});return ()=>{active=false}
 },[run]);
 if(!data)return <p role="status">{msg||'Loading evidence…'}</p>;
 const matched=data.rows.map((r,i)=>({r,i})).filter(({r,i})=>(!compound||compound===r.Compound)&&(!target||target===r.Target+' · '+r.Organism)&&(!kind||kind===r.Class)&&(!assay||assay===r.Assay)&&(!endpoint||endpoint===r.Endpoint)&&(!only||chosen.includes(i)));
 function filter(label:string,value:string,update:(s:string)=>void,get:(r:Row)=>string){
  const options=Array.from(new Set(data!.rows.map(get))).filter(Boolean);
  return options.length>0&&new Set(data!.rows.map(get)).size>1&&<label>{label}<select value={value} onChange={e=>{update(e.target.value);more(60)}}><option value="">All · {options.length}</option>{options.map(v=><option key={v}>{v}</option>)}</select></label>
 }
 return <section className="assays">
 <h3>{run?'Assay evidence':'Tubulin · Colchicine site'}</h3>
 {data.notes&&<p>{data.notes}</p>}
 {!!data.excluded&&<p className="contextInfo">{data.excluded} annotations without a numeric compound–target measurement remain in the graph and full export.</p>}
 {data.coverage?.map((entry,i)=><small key={i}>{entry}</small>)}
 {data.rows.length===0?<p className="contextInfo">No numeric target assays returned. This does not establish inactivity. Try a protein name or a ChEMBL target ID with Protein selected. Check the original graph for other evidence.</p>:<>
 <p>Compare within one assay, target, organism, format and endpoint. Check qualifiers and protocol. No pooled ranking. Missing fields appear as —.</p>
 <small>Concentrations in nM use M × 10⁹, mM × 10⁶, µM × 10³ or pM ÷ 10³. Original values remain alongside. Coverage is limited to retrieved records.</small>
 <div className="assayFilters">{filter('Compound',compound,focus,r=>r.Compound)}{filter('Target and organism',target,aim,r=>r.Target+' · '+r.Organism)}{filter('Assay class',kind,group,r=>r.Class)}
 {filter('Assay ID',assay,choose,r=>r.Assay)}{filter('Endpoint',endpoint,measure,r=>r.Endpoint)}
 </div>
 {run&&<div className="evidenceActions"><button aria-pressed={only} onClick={()=>subset(!only)}>{only?'All records':'Selected only'}</button>
 <button onClick={()=>{group('');choose('');focus('');aim('');measure('');subset(false);more(60)}}>Clear filters</button></div>}
 <p>{matched.length} of {data.rows.length} measurements · {chosen.length} selected across filters</p>
 {matched.length===0?<p>No measurements for this selection. Older runs may lack assay metadata.</p>:<div className="assayScroll" tabIndex={0} aria-label="Scrollable assay results">
 <table><thead><tr>{run&&<th>Save</th>}{fields.map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>
 {matched.slice(0,limit).map(({r,i})=><tr key={i} className={chosen.includes(i)?"picked":""}>{run&&<td className="pickCell"><label><input aria-label={'Select measurement '+(i+1)} type="checkbox" checked={chosen.includes(i)} onChange={e=>{mark(false);say("");pick(e.target.checked?[...chosen,i]:chosen.filter(x=>x!==i))}}/></label></td>}
 {fields.map(k=><td key={k}>{k==='Compound'&&r[k].split(' · ').length>2?<details><summary>{r[k].split(' · ').slice(0,2).join(' · ')}</summary><code>{r[k]}</code></details>:k==='Citation'&&/^CHEMBL[0-9]+$/.test(r[k])?<a target="_blank" rel="noreferrer" href={'https://www.ebi.ac.uk/chembl/explore/document/'+r[k]}>{r[k]}</a>:r[k]||'—'}</td>)}</tr>)}</tbody></table></div>}
 {matched.length>limit&&<button onClick={()=>more(limit+60)}>Show more</button>}
 {run?<><label>Project<input value={project} maxLength={120} onChange={e=>{name(e.target.value);mark(false);say("")}}/></label>
 <label>Private notes<textarea value={notes} maxLength={4000} onChange={e=>{note(e.target.value);mark(false);say("")}}/></label>
  {chosen.length>500&&<p role="alert">Remove {chosen.length-500} selections to save this project.</p>}
 <small>One saved selection per run, up to 500 rows. Saving replaces your previous selection for this run. The full workbook is unchanged.</small>
 <button disabled={!chosen.length||chosen.length>500||!project.trim()} onClick={async()=>{
 try{await call('search/'+run+'/shortlist',{method:'PUT',body:JSON.stringify({rows:chosen,project,notes,fingerprint:data.fingerprint})});mark(true);say('Saved privately.')}
 catch(e){say(String(e))}
 }}>Save shortlist</button>
 {saved&&<button onClick={()=>excel(run).catch(e=>say(String(e)))}>Download saved Excel</button>}</>:<a className="download" href="/api/example/tubulin/excel">Download complete example · Excel</a>}
 <p role="status">{msg}</p></>} </section>
}
