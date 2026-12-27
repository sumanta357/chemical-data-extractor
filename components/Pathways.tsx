"use client";
import {useEffect,useState} from 'react';
import {authHeaders} from '@/lib/billing';

import CompoundLink,{RecordLink} from './CompoundLink';

type Row={id:string;name:string;species:string;mapped:string;relation:string;accession:string};
export default function Pathways({id}:{id:string}){
 const [result,set]=useState<{query:string;rows:Row[]}>(),[error,fail]=useState(false);
 const [species,filter]=useState(''),[limit,more]=useState(50);
 useEffect(()=>{
  const ctl=new AbortController();
  authHeaders().then(headers=>fetch('/api/search/'+id+'/pathways',{headers,cache:'no-store',signal:ctl.signal}))
   .then(r=>{if(!r.ok)throw Error();return r.json()}).then(set).catch(()=>{if(!ctl.signal.aborted)fail(true)});
  return ()=>ctl.abort();
 },[id]);
 if(!result)return <p role="status">{error?'Pathway files unavailable. Check run details.':'Reading graph…'}</p>;
 const rows=result.rows.filter(r=>!species||species===(r.species||'Unknown'));
 return <section className="assays"><h3>Pathway lookup</h3>
  <p>Input · {result.query}. Graph links show database associations. They do not establish enrichment or direct experimental activity.</p>
  {!rows.length?<p>No pathway mapping in this export. Check source coverage before changing the identifier.</p>:<>
  <label>Species<select value={species} onChange={e=>filter(e.target.value)}><option value="">All</option>{Array.from(new Set(result.rows.map(r=>r.species||'Unknown'))).map(s=><option key={s}>{s}</option>)}</select></label>
  <p>{rows.length} graph rows · original nodes.csv and edges.csv in Files</p>
  <div className="assayScroll" tabIndex={0} aria-label="Pathway records"><table><thead><tr><th>Pathway</th><th>Species</th><th>Linked ID</th><th>Relation</th><th>Record</th></tr></thead>
  <tbody>{rows.slice(0,limit).map((r,i)=><tr key={i}><td>{r.name||r.id}</td><td>{r.species||'Unknown'}</td><td>{r.mapped?.startsWith('COMPOUND:')?<CompoundLink run={id} name={r.mapped} uid={r.mapped}/>:r.mapped?<RecordLink uid={r.mapped}/>:'Unmatched'}</td><td>{r.relation||'—'}</td><td>{/^R-[A-Z]{3}-[0-9]+$/.test(r.accession)?<a href={'https://reactome.org/content/detail/'+r.accession} target="_blank" rel="noreferrer">{r.accession} ↗</a>:/^PATHWAY:KEGG:/.test(r.id)?<a href={'https://www.kegg.jp/entry/'+encodeURIComponent(r.accession)} target="_blank" rel="noreferrer">{r.id} ↗</a>:r.id}</td></tr>)}</tbody></table></div>
  {rows.length>limit&&<button onClick={()=>more(limit+50)}>Show more</button>}</>}
 </section>
}
