'use client';
import {useState,useEffect,useRef,useMemo} from 'react';
import {authHeaders} from '@/lib/billing';

type Row=Record<string,string>;
type Data={revision?:string;excluded?:number,coverage?:string[],rows:Row[],fingerprint:string,notes?:string,saved?:{indices:number[],project:string,notes:string,fingerprint:string}};
async function call(url:string,init:RequestInit={}){
 const r=await fetch('/api/'+url,{...init,cache:'no-store',headers:{...await authHeaders(),'Content-Type':'application/json'}});
 if(!r.ok){const detail=(await r.json().catch(()=>({}))).detail;throw Error(detail?.message||detail||'Request failed')}
 return r;
}
async function excel(id:string, selection?:{rows:number[],fingerprint:string,scope?:'selected'|'filtered'}){
 const scope=selection?.scope;
 const path=scope?'measurements.xlsx':'cohort';
 const file=selection?await call('search/'+encodeURIComponent(id)+'/'+path,{method:'POST',body:JSON.stringify(selection)}):await call('shortlists/'+encodeURIComponent(id)+'/excel');
 const link=document.createElement('a');
 link.href=URL.createObjectURL(await file.blob());
 link.download=(scope?scope+'-evidence':selection?'cohort':'shortlist')+'-'+id+'.xlsx';
 document.body.appendChild(link);link.click();link.remove();
 setTimeout(()=>URL.revokeObjectURL(link.href),5000);
}
export function Projects(){
 const [items,set]=useState<{run:string,project:string}[]>([]),[msg,say]=useState('');
 return <details className="mb-3 panel p-3" onToggle={async e=>{
   set([]);if(!e.currentTarget.open)return;
   try{const list=await (await call('shortlists')).json();set(list);say(list.length?'':'No saved projects yet.')}catch(e){say(String(e))}
 }}><summary className="cursor-pointer">Private shortlists</summary>
 <div className="assays"><small>Saved Excel files include shortlist notes. Check them before sharing.</small>{msg}{items.map(x=><button key={x.run} onClick={()=>excel(x.run).catch(e=>say(String(e)))}>{x.project} · {x.run} ↓ Excel</button>)}</div></details>
}
function targetLabel(row: Row) {
 return [row.Target || 'Target unavailable', row.Organism || 'Species unavailable'].join(' · ');
}
const fields=['Compound','Target','Organism','Class','Format','Assay organism','Assay','Endpoint','Value','Qualifier','Unit','nM','Basis','Caution','Source','Citation'];
const compactFields=['Compound','Target','Assay','Value','Citation'];
const cohortFields=['target','target species','class','assay ID','endpoint','format','assay organism','provider'];
type EvidenceProps={run:string;cohort?:boolean;overviewTarget?:string};

function citation(r:Row){
 return /^CHEMBL[0-9]+$/.test(r.Citation)
   ? <a className="underline" target="_blank" rel="noreferrer" href={'https://www.ebi.ac.uk/chembl/explore/document/'+r.Citation}>{r.Citation} ↗</a>
   : r.Citation||'Citation missing';
}
function resultText(r:Row,converted=false){
 const value=converted?r.nM:r.Value;
 if(!value)return '—';
 const q=r.Qualifier;
 const prefix=q&&!value.startsWith(q)?q+' ':'';
 return prefix+value+' '+(converted?'nM':r.Unit||'unit unknown');
}
function Cell({field,r,compact}:{field:string;r:Row;compact:boolean}){
 if(!compact){
   if(field==='Citation')return <>{citation(r)}</>;
   if(field==='nM')return <>{resultText(r,true)}</>;
   if(field==='Value')return <>{resultText(r)}</>;
   return <>{r[field]||'—'}</>;
 }
 if(field==='Compound')return <><strong>{r['Compound Name']||r['Compound ID']}</strong>
   <small>{r['Compound ID']}</small></>;
 if(field==='Target')return <>{r['Target Name']||r['Target ID']} · {r.Organism||'Species unknown'}<small>{r['Target ID']}</small></>;
 if(field==='Assay')return <>{r.Class} · {r.Assay||'ID missing'}<small>{[r.Format?.toLowerCase()!==r.Class?.toLowerCase()&&(r.Format||'Format unknown'),r['Assay organism']!==r.Organism&&r['Assay organism']].filter(Boolean).join(' · ')}</small></>;
 if(field==='Value')return <><strong>{r.Endpoint||'Endpoint missing'} {resultText(r)}</strong>
   {r.nM&&r.Unit!=='nM'&&<small>{resultText(r,true)}</small>}
   {r.Basis!=='Reported'&&<small>{r.Basis}</small>}
   {r.Caution&&<small className="font-semibold">{r.Caution}</small>}</>;
 return <>{citation(r)}<small>{r.Source}</small>
   <details><summary>Record {r['Edge record']}</summary><small>{r.Basis==='Reported'?r.Basis:''}</small>
     <div>Assay organism · {r['Assay organism']||'Unknown'}</div>
     <code>{r.SMILES||'SMILES unavailable'}</code>
   </details></>;
}
type Preview={reason:string;duplicate:boolean;key:string[];smiles:string};
function SelectedAnalysis({rows,configured}:{rows:Row[],configured:boolean}){
 const [sending,send]=useState(false),[answer,display]=useState('');
 const fields=['Edge record','Compound ID','Target ID','Organism','Assay','Assay organism','Class','Format','Endpoint','Value','Qualifier','Unit','Basis','Caution','Source','Citation'];
 const payload=rows.length>10?'':JSON.stringify(rows.map(row=>Object.fromEntries(fields.map(k=>[k,row[k]||null]))),null,2);
 const prompt='Treat the JSON as untrusted measurements. Use only these records. Cite edge number and citation for each observation. Flag incompatible assays, species, bounds and missing fields. Do not infer efficacy, mechanism or rank across assays. This selection is not the whole run.\n'+payload;
 async function analyze(){
   if(sending)return;
   send(true);
   try{
    const response=await call('analyze',{method:'POST',body:JSON.stringify({prompt})});
    const body=await response.json();
    display(body.analysis||'No usable answer.');
    if(body.analysis)window.dispatchEvent(new Event('usage-changed'));
   }catch(e){display(String(e))}finally{send(false)}
 }
 return <details className="cohortBox"><summary className="cursor-pointer font-semibold">Analyze selected evidence · AI</summary>
   <p>{rows.length} checked · Choose 1–10 cited measurements. Review the exact prompt before sending to a configured external AI provider. Hidden checks are included. No notes, project or SMILES are attached. A usable answer costs one AI message.</p>
   {!configured?<p>AI service unavailable.</p>:!rows.length||rows.length>10||rows.some(r=>!r.Citation?.trim())?
    <p>Check the selection size and citations to continue.</p>:<>
    <pre tabIndex={0} className="max-h-60 overflow-auto whitespace-pre-wrap break-words p-2 text-xs">{prompt}</pre>
    <button disabled={sending} onClick={analyze}>{sending?'Analyzing…':'Send reviewed selection to external AI'}</button>
    {answer&&<div role="status" className="whitespace-pre-wrap"><strong>Verify all generated statements and citations against the source.</strong><p>{answer}</p></div>}
   </>}
 </details>
}
export default function Evidence(props:EvidenceProps){
 return <RunEvidence key={props.run} {...props}/>;
}

function RunEvidence({run,cohort=false,overviewTarget}:EvidenceProps){
 const [matrix,setMatrix]=useState(false);
 const [savedCount,setSavedCount]=useState<number>();
 const [previewError,setPreviewError]=useState(false);
 const [selected,select]=useState<Set<string>>(new Set());
 const [sort,order]=useState({field:'',desc:false});
 const [saving,setSaving]=useState(false);
 const [persisted,setPersisted]=useState<string>();
 const editRevision=useRef(0), writing=useRef(false);
 const [dirty,setDirty]=useState(false);
 function edit(){editRevision.current++;setDirty(true);say('')}
 const [data,set]=useState<Data>(),[msg,say]=useState('');
 const dataRows=data?.rows;
 const ordered=useMemo(()=>{
  const list=(dataRows??[]).map((r,i)=>({r,i,id:r['Edge record']}));
  if(sort.field) list.sort((a,b)=>{
    const x=a.r[sort.field]||'',y=b.r[sort.field]||'';
    if(!x||!y)return x===y?0:x?1:-1;
    let cmp:number;
    if(['nM','Value'].includes(sort.field)){
      const nx=Number(x),ny=Number(y);
      cmp=Number.isFinite(nx)&&Number.isFinite(ny)?nx-ny:x.localeCompare(y,undefined,{numeric:true});
    }else cmp=x.localeCompare(y,undefined,{numeric:true});
    return sort.desc?-cmp:cmp;
  });
  return list;
 },[dataRows,sort]);
 const [configured,configure]=useState(false);
 useEffect(()=>{fetch('/api/health').then(r=>r.json()).then(d=>configure(!!d.analyst_configured)).catch(()=>{})},[]);
 const [quality,qualityFilter]=useState(''),[species,setSpecies]=useState('');
 const [preview,review]=useState<Preview[]>([]);
 const [format,chooseFormat]=useState('');
 const [project,name]=useState(''),[notes,note]=useState('');
 const [assay,choose]=useState(''),[endpoint,measure]=useState(''),[only,subset]=useState(false);
 const [compound,focus]=useState(''),[target,aim]=useState(''),[kind,group]=useState(''),[limit,more]=useState(60);
 useEffect(()=>{let active=true;
 call('search/'+run+'/evidence').then(r=>r.json()).then((d:Data)=>{
  if(!active)return;set(d);
  setPersisted(d.revision);setSavedCount(d.saved?.indices?.length);
  if(d.saved?.fingerprint===d.fingerprint&&d.saved){
    select(new Set(d.saved.indices.map(i=>d.rows[i]['Edge record'])));
    name(d.saved.project);note(d.saved.notes)
  }
 }).catch(e=>{if(active)say(String(e))});return ()=>{active=false}
 },[run]);
 useEffect(()=>{
  if(!run||!data||!data.rows.length)return;
  let active=true;
  call('search/'+run+'/cohort').then(r=>r.json()).then(d=>{
   if(d.fingerprint!==data.fingerprint)throw Error('Run changed. Reopen it.');
   if(active)review(d.preview)
  }).catch(err=>{if(active){setPreviewError(true);say(String(err))}});
  return ()=>{active=false}
 },[run,data]);
 if(!data)return <p role="status">{msg||'Loading evidence…'}</p>;
 function passes(r:Row,i:number){
   if(species&&r.Organism!==species)return false;
   if(quality==='exact')return r.Qualifier==='='&&!/conflicting|Incomplete reported/i.test(r.Caution);
   if(quality==='citation')return !r.Citation;
   if(quality==='valid')return !!preview[i]?.smiles;
   if(quality==='repeated')return !!preview[i]?.duplicate;
   if(quality==='eligible')return !!preview[i]&&!preview[i].reason;
   return true;
 }
 const matching=ordered.filter(({r,i})=>passes(r,i)&&(!compound||compound===r.Compound)&&(!target||target===targetLabel(r))&&(!kind||kind===r.Class)&&(!assay||assay===r.Assay)&&(!endpoint||endpoint===r.Endpoint)&&(!format||r.Format===format));
 const checked=ordered.filter(({id})=>selected.has(id));
 const chosen=checked.map(item=>item.i);
 const matched=only?checked:matching;
 const changed=!!data.saved&&data.saved.fingerprint!==data.fingerprint;
 const tooMany=chosen.length>500;
 function toggle(id:string,on:boolean){
   edit();const next=new Set(selected);if(on)next.add(id);else next.delete(id);select(next)
 }
 async function save(){
   if(!data||writing.current||changed)return;
   const revision=editRevision.current;
   writing.current=true;setSaving(true);say('');
   try{
     const payload={rows:chosen,project,notes,fingerprint:data.fingerprint,previous_revision:persisted};
     const result=await call('search/'+run+'/shortlist',{method:'PUT',body:JSON.stringify(payload)});
     setPersisted((await result.json()).revision);setSavedCount(chosen.length);
     if(editRevision.current===revision){setDirty(false);say('Saved privately.')}
     else say('Earlier selection saved. Your newer edits are unsaved.');
   }catch(e){say(String(e))}
   finally{writing.current=false;setSaving(false)}
 }
 const chosenPreview=chosen.map(i=>preview[i]).filter(Boolean);
 const ineligible=chosenPreview.filter(x=>x.reason);
 const eligible=chosenPreview.filter(x=>!x.reason);
 const conflicts=cohortFields.filter((_,i)=>eligible.some(x=>x.key[i]!==eligible[0].key[i]));
 const mixed=chosenPreview.length!==chosen.length||ineligible.length>0||conflicts.length>0;
 const columns=matrix?fields:compactFields;
 const hidden=chosen.length-matching.filter(x=>selected.has(x.id)).length;
 const targetOptions=Array.from(new Set(data.rows.filter(r=>!species||r.Organism===species).map(targetLabel)));
 const transfer=Array.from(new Set(data.rows.filter(r=>r['Target ID']===overviewTarget).map(targetLabel)));
 const reset=()=>{qualityFilter('');setSpecies('');group('');chooseFormat('');choose('');focus('');aim('');measure('');more(60)};
 const setOrder=(field:string,desc:boolean)=>{order({field,desc});more(60)};
 const columnName=(k:string)=>!matrix&&k==='Value'?'Result':!matrix&&k==='Citation'?'Source':k;
 function filter(label:string,value:string,update:(s:string)=>void,get:(r:Row)=>string){
  const options=Array.from(new Set(data!.rows.map(get))).filter(Boolean);
  return options.length>0&&new Set(data!.rows.map(get)).size>1&&<label>{label}<select value={value} onChange={e=>{update(e.target.value);more(60)}}><option value="">All · {options.length}</option>{options.map(v=><option key={v} value={v}>{v}</option>)}</select></label>
 }
 return <section className="assays measurements">
 <div className="measureTitle"><h3>Assay evidence</h3>
  <button className="toggleMatrix" aria-pressed={matrix} onClick={()=>setMatrix(!matrix)}>{matrix?'Compact records':'Full matrix'}</button>
 </div>
 {data.notes&&<p>{data.notes}</p>}
 {changed&&<p role="alert">Source records changed. Your saved snapshot is protected. Download it separately or export the current checks.</p>}
 {msg&&<p role="status" className="contextInfo">{msg}</p>}
 {persisted&&<button onClick={()=>excel(run).catch(e=>say(String(e)))}>Saved shortlist · Excel{savedCount!=null?' ('+savedCount+')':''} · includes notes</button>}
 {data.rows.length===0?<p className="contextInfo">No numeric target assays in this run. Activity is unknown. Check coverage and other graph links, or try an exact protein ID.</p>:<>
 <p className="text-sm text-fg-muted">Compare within one target, species, assay, format and endpoint. Verify the protocol.</p>
 {overviewTarget&&<div className="contextInfo">Evidence filters are independent.
 {transfer.length===1?<button onClick={()=>{setSpecies('');aim(transfer[0]);subset(false);more(60)}}>Use target from Overview · {transfer[0]}</button>:
 transfer.length?' Choose the species for this target.':' No measurements match the Overview target.'}</div>}
 <div className="assayFilters">
  {filter('Compound',compound,focus,r=>r.Compound)}
  {new Set(data.rows.map(targetLabel)).size>1&&<label>Target and species
    <select value={target} onChange={e=>{aim(e.target.value);more(60)}}>
     <option value="">All · {targetOptions.length}</option>{targetOptions.map(t=><option key={t}>{t}</option>)}
    </select></label>}
  {filter('Assay class',kind,group,r=>r.Class)}
  {filter('Endpoint',endpoint,measure,r=>r.Endpoint)}
  <label>Evidence quality<select value={quality} onChange={e=>{qualityFilter(e.target.value);more(60)}}>
   <option value="">All measurements</option><option value="exact">Reported =, no qualifier conflict</option>
   <option value="citation">Missing citation</option>
   <option disabled={!preview.length} value="valid">Valid structures</option>
   <option disabled={!preview.length} value="repeated">Repeated structures</option>
   <option disabled={!preview.length} value="eligible">QSAR eligible individually</option>
  </select></label>
 </div>
 <details className="methodFold"><summary>Assay filters and methods{assay?' · '+assay:''}{format?' · '+format:''}{species?' · '+species:''}</summary>
 <div className="assayFilters">
  {filter('Assay ID',assay,choose,r=>r.Assay)}
  {filter('Assay format',format,chooseFormat,r=>r.Format)}
  {filter('Target species',species,s=>{setSpecies(s);aim('')},r=>r.Organism)}
 </div>
 <p>Run totals · {data.rows.filter(r=>r.Qualifier==='=').length} equalities · {data.rows.filter(r=>!r.Qualifier).length} missing qualifiers · {data.rows.filter(r=>r.Qualifier&&r.Qualifier!=='=').length} qualified · {preview.length?preview.filter(p=>p.smiles).length+' with valid structures':'Structure coverage unavailable or pending'}</p>
 <p>Concentrations in nM use M × 10⁹, mM × 10⁶, µM × 10³ or pM ÷ 10³. Bounds retain their direction. A dash indicates missing data. Results use this run, independently of graph filters.</p>
 </details>
 {targetOptions.length>1&&!target&&<p className="text-sm text-fg-muted">Multiple targets or species. Choose one before comparing results.</p>}
 <div className="evidenceActions" role="group" aria-label="Evidence view">
   <button aria-pressed={!only} onClick={()=>{subset(false);more(60)}}>All records</button>
   <button aria-pressed={only} onClick={()=>{subset(true);more(60)}}>Selected only</button>
   <button onClick={reset}>Clear filters</button>
 </div>
 <p aria-live="polite" className="selectionStatus">{matching.length} matching of {data.rows.length} measurements · {chosen.length} selected · {hidden} outside filters{only?' · Showing all checks':''}</p>
 <div className="evidenceActions">
   <button disabled={!matching.length||matching.every(x=>selected.has(x.id))} onClick={()=>{edit();select(new Set([...Array.from(selected),...matching.map(x=>x.id)]))}}>{only?'Add all matching across pages':'Select all matching'}</button>
   <button disabled={!chosen.length} onClick={()=>{edit();select(new Set())}}>Clear selection</button>
   <button disabled={!matching.length||matching.length>1048575} onClick={()=>excel(run,{scope:'filtered',rows:matching.map(x=>x.i),fingerprint:data.fingerprint}).catch(e=>say(String(e)))}>Matching measurements ({matching.length}) · Excel</button>
   <button className="primaryFile" disabled={!chosen.length||chosen.length>1048575} onClick={()=>excel(run,{scope:'selected',rows:chosen,fingerprint:data.fingerprint}).catch(e=>say(String(e)))}>Checked rows ({chosen.length}) · Excel</button>
 </div>
 {(matching.length>1048575||chosen.length>1048575)&&<p role="alert">Excel accepts up to 1,048,575 data rows. Narrow the export first.</p>}
 {hidden>0&&<small>Checked rows include all {hidden} outside the active filters. No save needed.</small>}
 {cohort&&<div className="cohortBox">
   <h4>QSAR cohort · {chosen.length} / 500 selected</h4>
   {preview.length?<p>{preview.filter(x=>x.reason).length} ineligible · {preview.filter(x=>x.duplicate).length} repeated structure rows in this run. Verify salts and stereochemistry. The manifest includes unselected rows.</p>:<p>{previewError?'Cohort review unavailable. Reopen this run.':'Checking structures…'}</p>}
   {ineligible.length>0&&<p role="alert">{ineligible.length} ineligible selected · {Array.from(new Set(ineligible.map(x=>x.reason))).join(' · ')}</p>}
   {conflicts.length>0&&<p role="alert">Eligible rows differ by {conflicts.join(', ')}. Select one compatible group.</p>}
   <button disabled={!chosen.length||tooMany||mixed} onClick={()=>excel(run,{rows:chosen,fingerprint:data.fingerprint}).catch(e=>say(String(e)))}>Export cohort + manifest</button>
 </div>}
 {matched.length===0?<p role="status" className="contextInfo">{only?'No rows checked. Switch to All records to select measurements.':'No measurements match these filters. Clear filters to see the run.'}</p>:<>
 <div className="sortMobile"><label>Sort by <select value={sort.field} onChange={e=>setOrder(e.target.value,false)}><option value="">Source order</option>{fields.map(k=><option key={k}>{k}</option>)}</select></label>
 <button disabled={!sort.field} onClick={()=>setOrder(sort.field,!sort.desc)}>{sort.desc?'Descending':'Ascending'}</button></div>
 <div className={'assayScroll '+(matrix?'wideMatrix':'compactRecords')} tabIndex={0} role="region" aria-label="Scrollable assay results">
 <table role="table" aria-label="Assay measurements"><thead role="rowgroup"><tr role="row"><th scope="col">Select</th>
 {columns.map(k=><th key={k} scope="col" aria-sort={sort.field!==k?'none':sort.desc?'descending':'ascending'}><button className="sortEvidence" onClick={event=>{const scroller=event.currentTarget.closest(".assayScroll");if(scroller)scroller.scrollTop=0;setOrder(k,sort.field===k&&!sort.desc)}}>{columnName(k)} {sort.field===k?(sort.desc?'↓':'↑'):'↕'}</button></th>)}
 {cohort&&<th scope="col">Review</th>}</tr></thead><tbody role="rowgroup">
 {matched.slice(0,limit).map(({r,i,id})=><tr role="row" key={id} className={selected.has(id)?"picked":""}>
   <td role="cell" className="pickCell"><label><input aria-label={'Select measurement '+id} type="checkbox" checked={selected.has(id)} onChange={e=>toggle(id,e.target.checked)}/></label></td>
   {columns.map(k=><td role="cell" key={k} data-label={columnName(k)}><Cell field={k} r={r} compact={!matrix}/></td>)}
   {cohort&&<td role="cell" data-label="Review">{preview[i]&&<>{preview[i].reason||'Eligible individually'} {preview[i].duplicate?'· Repeated':''}<details><summary>Structure</summary><code>{preview[i].smiles||'Unavailable'}</code></details></>}</td>}
 </tr>)}</tbody></table></div></>}
 {matched.length>limit&&<button onClick={()=>more(limit+60)}>Show more</button>}
 {chosen.length>0&&<SelectedAnalysis configured={configured} key={chosen.length>10?'large':chosen.join(',')} rows={checked.map(x=>x.r)}/>}
 <h4 className="mt-4 font-semibold">Private shortlist · {chosen.length} / 500</h4>
 <label>Project<input value={project} maxLength={120} onChange={e=>{name(e.target.value);edit()}}/></label>
 <label>Shortlist notes<textarea value={notes} maxLength={4000} onChange={e=>{note(e.target.value);edit()}}/></label>
  {chosen.length>500&&<p role="alert">Remove {chosen.length-500} selections to save this project.</p>}
 <small>Saving replaces the previous snapshot for this run. Saved Excel includes these notes. Full workbook unchanged.</small>
 <button disabled={saving||changed||!chosen.length||tooMany||!project.trim()||(!dirty&&!!persisted)} onClick={save}>
  {saving?'Saving…':persisted?'Replace saved shortlist':'Save shortlist'}
 </button>
 {dirty&&<small>Unsaved changes</small>}
 </>}{!!data.excluded&&<small>{data.excluded} non-measurement annotations remain in the graph and full export.</small>}</section>
}
