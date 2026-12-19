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
async function excel(id:string, cohort?:{rows:number[],fingerprint:string}){
 const file=cohort?await call('search/'+id+'/cohort',{method:'POST',body:JSON.stringify(cohort)}):await call('shortlists/'+encodeURIComponent(id)+'/excel');
 const link=document.createElement('a');
 link.href=URL.createObjectURL(await file.blob());link.download=(cohort?'cohort-':'shortlist-')+id+'.xlsx';document.body.appendChild(link);link.click();link.remove();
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
function targetLabel(row: Row) {
 return [row.Target || 'Target unavailable', row.Organism || 'Species unavailable'].join(' · ');
}
const fields=['Compound','Target','Organism','Class','Format','Assay organism','Assay','Endpoint','Value','Qualifier','Unit','nM','Basis','Caution','Source','Citation'];
type Preview={reason:string;duplicate:boolean;key:string[];smiles:string};
export default function Evidence({run,cohort=false}:{run?:string;cohort?:boolean}){
 const [preview,review]=useState<Preview[]>([]);
 const [format,chooseFormat]=useState('');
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
 useEffect(()=>{
  if(!cohort||!run||!data)return;
  let active=true;
  call('search/'+run+'/cohort').then(r=>r.json()).then(d=>{
   if(d.fingerprint!==data.fingerprint)throw Error('Run changed. Reopen it.');
   if(active)review(d.preview)
  }).catch(err=>{if(active)say(String(err))});
  return ()=>{active=false}
 },[run,cohort,data]);
 if(!data)return <p role="status">{msg||'Loading evidence…'}</p>;
 const matched=data.rows.map((r,i)=>({r,i})).filter(({r,i})=>(!compound||compound===r.Compound)&&(!target||target===targetLabel(r))&&(!kind||kind===r.Class)&&(!assay||assay===r.Assay)&&(!endpoint||endpoint===r.Endpoint)&&(!format||r.Format===format)&&(!only||chosen.includes(i)));
 const key=chosen.length&&preview[chosen[0]]?JSON.stringify(preview[chosen[0]].key):'';
 const mixed=chosen.some(i=>!preview[i]||preview[i].reason||JSON.stringify(preview[i].key)!==key);
 const columns=run?fields:fields.filter(k=>!['Format','Basis','Assay organism'].includes(k));
 function filter(label:string,value:string,update:(s:string)=>void,get:(r:Row)=>string){
  const options=Array.from(new Set(data!.rows.map(get))).filter(Boolean);
  return options.length>0&&new Set(data!.rows.map(get)).size>1&&<label>{label}<select value={value} onChange={e=>{update(e.target.value);more(60)}}><option value="">All · {options.length}</option>{options.map(v=><option key={v} value={v}>{v}</option>)}</select></label>
 }
 return <section className="assays">
 <h3>{run?'Assay evidence':'Tubulin · Colchicine site'}</h3>
 {run&&new Set(data.rows.map(targetLabel)).size>1&&!target&&<p role="status">Multiple target identities. Choose the target and organism below before comparing measurements.</p>}
 {data.notes&&<p>{data.notes}</p>}
 {!!data.excluded&&<p className="contextInfo">{data.excluded} {data.excluded===1?'annotation':'annotations'} without a numeric compound–target measurement {data.excluded===1?'remains':'remain'} in the graph and full export.</p>}
 {run&&<p className="contextInfo">All retrieved measurements · Independent of Overview filters. {data.coverage?.find(x=>/partial|unavailable|timeout|failed/i.test(x))||''}</p>}
 {data.rows.length===0?<p className="contextInfo">No numeric target assays returned. This does not establish inactivity. Try a protein name or a ChEMBL target ID with Protein selected. Check the original graph for other evidence.</p>:<>
 <p>Compare within one assay, target, organism, format and endpoint. Check qualifiers and protocol. No pooled ranking. Missing fields appear as —.</p>
 <small>Concentrations in nM use M × 10⁹, mM × 10⁶, µM × 10³ or pM ÷ 10³. Original values remain alongside. Coverage is limited to retrieved records.</small>
 <div className="assayFilters">{filter('Compound',compound,focus,r=>r.Compound)}{filter('Target and organism',target,aim,targetLabel)}{filter('Assay class',kind,group,r=>r.Class)}
 {filter('Assay format',format,chooseFormat,r=>r.Format)}{filter('Assay ID',assay,choose,r=>r.Assay)}{filter('Endpoint',endpoint,measure,r=>r.Endpoint)}
 </div>
 {run&&<div className="evidenceActions"><button aria-pressed={only} onClick={()=>subset(!only)}>{only?'All records':'Selected only'}</button>
 <button onClick={()=>{group('');chooseFormat('');choose('');focus('');aim('');measure('');subset(false);more(60)}}>Clear filters</button></div>}
 <p>{matched.length} of {data.rows.length} measurements · {chosen.length} selected across filters</p>
 {cohort&&<div className="cohortBox">
  <h4>QSAR cohort · exact concentrations</h4>
  <p>Choose one target, species, class, protocol, format and endpoint. Verify missing metadata. Bounds stay in the evidence table. Matching isomeric structures are flagged and retained, including separate salt forms.</p>
  {preview.length>0?<p>{preview.filter(x=>x.reason).length} ineligible · {preview.filter(x=>x.duplicate).length} rows with repeated structures across this run. Unselected rows appear in the manifest.</p>:<p>Checking structures…</p>}
  {mixed&&<p role="alert">Review the selected rows. One or more are ineligible or belong to different cohorts.</p>}
  <button disabled={!chosen.length||chosen.length>500||mixed} onClick={()=>run&&excel(run,{rows:chosen,fingerprint:data.fingerprint}).catch(e=>say(String(e)))}>Export cohort + manifest</button>
 </div>}
 {matched.length===0?<p>No measurements for this selection. Older runs may lack assay metadata.</p>:<div className="assayScroll" tabIndex={0} aria-label="Scrollable assay results">
 <table><thead><tr>{run&&<th>Save</th>}{cohort&&<th>Review</th>}{columns.map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>
 {matched.slice(0,limit).map(({r,i})=><tr key={i} className={chosen.includes(i)?"picked":""}>{run&&<td className="pickCell"><label><input aria-label={'Select measurement '+(i+1)} type="checkbox" checked={chosen.includes(i)} onChange={e=>{mark(false);say("");pick(e.target.checked?[...chosen,i]:chosen.filter(x=>x!==i))}}/></label></td>}
 {cohort&&<td>{preview[i]&&<>{preview[i].reason||'Eligible'} {preview[i].duplicate?'· Repeated':''}<details><summary>Structure</summary><code>{preview[i].smiles||'Unavailable'}</code></details></>}</td>}
 {columns.map(k=><td key={k}>{k==='Compound'&&r[k].split(' · ').length>2?<details><summary>{r[k].split(' · ').slice(0,2).join(' · ')}</summary><code>{r[k]}</code></details>:k==='Citation'&&/^CHEMBL[0-9]+$/.test(r[k])?<a target="_blank" rel="noreferrer" href={'https://www.ebi.ac.uk/chembl/explore/document/'+r[k]}>{r[k]}</a>:r[k]||'—'}</td>)}</tr>)}</tbody></table></div>}
 {matched.length>limit&&<button onClick={()=>more(limit+60)}>Show more</button>}
 {run?<><label>Project<input value={project} maxLength={120} onChange={e=>{name(e.target.value);mark(false);say("")}}/></label>
 <label>Private notes<textarea value={notes} maxLength={4000} onChange={e=>{note(e.target.value);mark(false);say("")}}/></label>
  {chosen.length>500&&<p role="alert">Remove {chosen.length-500} selections to save this project.</p>}
 <small>One saved selection per run, up to 500 rows. Saving replaces your previous selection for this run. The full workbook is unchanged.</small>
 <button disabled={!chosen.length||chosen.length>500||!project.trim()} onClick={async()=>{
 try{await call('search/'+run+'/shortlist',{method:'PUT',body:JSON.stringify({rows:chosen,project,notes,fingerprint:data.fingerprint})});mark(true);say('Saved privately.')}
 catch(e){say(String(e))}
 }}>Save shortlist</button>
 {saved&&<button onClick={()=>excel(run).catch(e=>say(String(e)))}>Download saved shortlist · Excel</button>}</>:<a className="download" href="/api/example/tubulin/excel">Download complete example · Excel</a>}
 <p role="status">{msg}</p></>} </section>
}
