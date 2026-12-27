'use client';
import {useState,useEffect} from 'react';
import {authHeaders} from '@/lib/billing';

import {RecordLink} from './CompoundLink';
import Molecule,{Geometry} from './Molecule';

type DirectTarget={
 uid:string; name:string; organism?:string|null;
 links:{source:string;relation:string}[];
};
type Compound={id:number;direct_targets?:DirectTarget[];name:string;aliases:string[];smiles:string;formula:string;sources:string[];mw:number;logp:number;psa:number;rot:number;hbd:number;hba:number;flags:string[];eligible:boolean;veber:boolean;logbb:number;esters:number;biliary:string|null;alerts:string[];similarities:number[]};
type Study={reference?:number;warning?:string;capped:number;compounds:Compound[];skipped:number;rdkit:string;targets:{uid:string;name:string;organism:string;ids:number[]}[];groups:{target:string;assay:string;endpoint:string;unit:string;values:Record<string,number[]>}[]};
type Paper={title:string;authors:string;year:string;journal:string;doi:string;link:string};
const tabs=['Profile','ADMET screen','Compare','Targets','Literature','Report'];
function download(name:string,body:string,type:string){
 const a=document.createElement('a'),url=URL.createObjectURL(new Blob([body],{type}));
 a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),5000);
}
async function request(path:string,method='GET'){
 const res=await fetch(path,{method,headers:await authHeaders()});
 if(!res.ok)throw Error((await res.json().catch(()=>({}))).detail||'Service unavailable');
 return res;
}
function profile(c:Compound){
 return [['Molecular weight',c.mw+' Da'],['cLogP',c.logp],['Polar surface',c.psa+' Å²'],['Rotatable bonds',c.rot],['H-bond donors',c.hbd],['H-bond acceptors',c.hba]];
}
function screen(c:Compound){
 return [
 ['Absorption',c.veber?'Within Veber bounds':'Outside Veber bounds','≤10 rotatable bonds and TPSA ≤140 Å². Oral availability heuristic.'],
 ['Distribution','Approximate logBB '+c.logbb,'Clark equation with RDKit descriptors. Ionization and transporters omitted.'],
 ['Metabolism',c.esters+' ester motifs','Potential hydrolysis sites only. No CYP or half-life prediction.'],
 ['Excretion',c.biliary?c.biliary+' 475 Da':'Outside scope','Mass screen for possible anionic carboxylates. No clearance prediction.'],
 ['Toxicology',c.alerts.join(', ')||'No Brenk match','Structural alerts only. A negative result does not establish safety.']];
}
function Signals({c}:{c:Compound}){
 return c.eligible?<div className="signals">{screen(c).map(([k,v,help])=><div key={k}><b>{k}</b><strong>{v}</strong><small>{help}</small></div>)}</div>:<p>Choose a single supported organic structure. Mixtures and unsupported elements are excluded from ADMET screening.</p>
}
function references(items:Paper[]){
 return items.map((p,i)=><article key={i}><a target="_blank" rel="noreferrer" href={p.link}>{i+1}. {p.title}</a><p>{p.authors} {p.journal} ({p.year}). {p.doi&&'DOI '+p.doi}</p></article>);
}

export default function DiscoveryLab({id,query,partial}:{id:string;query:string;partial:boolean}){
 const base='/api/search/'+encodeURIComponent(id);
 const [data,setData]=useState<Study>(),[err,error]=useState(''),[selection,select]=useState(0),[tab,show]=useState('Profile');
 const [geometry,setGeometry]=useState<Geometry>(),[spin,three]=useState(false),[geoErr,geoError]=useState('');
 const [drawing,setDrawing]=useState<{compound:Compound;svg?:string;error?:string}>();
 const [papers,results]=useState<Paper[]>(),[loading,busy]=useState(false),[litError,issue]=useState(''),[term,filter]=useState('');
 const [threshold,setThreshold]=useState(0);
 useEffect(()=>{
   let live=true;
   request(base+'/discovery').then(r=>r.json()).then((v:Study)=>{
     if(!live)return;
     const exact=v.compounds.filter(c=>c.aliases.some(a=>a.toLowerCase()===query.trim().toLowerCase()));
     select(v.reference??(v.compounds.length===1&&!v.warning?0:exact.length===1&&!v.warning?exact[0].id:-1));setData(v);
   }).catch(e=>{if(live)error(String(e.message))});
   return ()=>{live=false};
 },[base,query]);
 const c=data ? data.compounds[selection] : undefined;
 useEffect(()=>{
   if(!c)return;
   let live=true;
   const url=base+'/molecule/'+c.id+'/';
   request(url+'svg').then(r=>r.text()).then(x=>{if(live)setDrawing({compound:c,svg:x})}).catch(e=>{if(live)setDrawing({compound:c,error:String(e.message)})});
   return ()=>{live=false};
 },[c,base]);
 useEffect(()=>{
   if(!c||!spin)return;
   let live=true;geoError('');setGeometry(undefined);
   const url=base+'/molecule/'+c.id+'/';
   request(url+'3d').then(r=>r.json()).then(x=>{if(live)setGeometry(x)}).catch(e=>{if(live)geoError(String(e.message))});
   return ()=>{live=false};
 },[c,base,spin]);
 async function searchPapers(){
   busy(true);issue('');
   try{results(await (await request(base+'/papers','POST')).json())}
   catch(e){issue((e as Error).message)}finally{busy(false)}
 }
 if(!data)return <p className="panel mt-4 p-4" role="status">{err||'Reading molecular structures…'}</p>;
 const compounds=data.compounds;
 const ranked=c?[...compounds].sort((a,b)=>c.similarities[b.id]-c.similarities[a.id]):[];
 const visible=c ? ranked.filter(row=>c.similarities[row.id]>=threshold) : [];
 const listed=papers?.filter(p=>[p.authors,p.journal,p.title,p.doi].join(' ').toLowerCase().includes(term.toLowerCase()))??[];
 const identity=(n:number)=>[compounds[n].name,...compounds[n].sources].join(' · ');
 const {svg, error:svgErr}=drawing && drawing.compound===c ? drawing : {};
 const img=svg?<img className="molPlate" alt={c?.name+' 2D structure'} src={'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg)}/>:null;
 const table=c && <div className="labScroll"><table><thead><tr>{['Compound','Tanimoto','MW','cLogP','TPSA','HBD','HBA','Ro5 flags'].map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>
 {visible.map(row=>{const score=c.similarities[row.id];return <tr key={row.id}><td><button title={row.smiles} onClick={()=>{select(row.id);show('Profile')}}>{identity(row.id)}</button></td><td><span className="tanimoto"><span className="tanimotoTrack" aria-hidden="true"><span className="tanimotoFill" style={{width:(score*100).toFixed(0)+'%'}}/></span><span className="tabular-nums">{score.toFixed(3)}</span></span></td><td>{row.mw}</td><td>{row.logp}</td><td>{row.psa}</td><td>{row.hbd}</td><td>{row.hba}</td><td>{row.eligible?row.flags.length?row.flags.join('; '):'None':'—'}</td></tr>})}</tbody></table></div>;
 return <section id="discovery" className="labPanel">
  <header><div><h2>Structure coverage</h2>
    <p>{compounds.length} of up to 40 unique structures · {data.skipped-data.capped} missing or invalid rows · {data.capped} rows over cap{data.capped>0?' · Partial coverage':''}</p>
    {data.warning&&<small>{data.warning}</small>}</div></header>
  <nav aria-label="Scientific analysis">{tabs.map(k=><button key={k} aria-pressed={tab===k} onClick={()=>show(k)}>{k}</button>)}</nav>
  <div className="labBody">
   <div className="labTools">{!!compounds.length&&<label>Reference structure<select value={selection} onChange={e=>{select(+e.target.value);three(false);setThreshold(0)}}><option value={-1}>Choose exact structure</option>{compounds.map(row=><option key={row.id} value={row.id}>{identity(row.id)}</option>)}</select></label>}
   </div>
   {!c&&!['Literature','Targets'].includes(tab)&&<p>{compounds.length?'Choose a reference above to inspect its structure.':'No supported structures. See Evidence for measurements.'}</p>}
   {c&&(tab==='ADMET screen'||tab==='Profile')&&<div className="labGrid">
    <div className="plate"><div className="labTools">{['2D','3D'].map(k=><button key={k} aria-pressed={spin===(k==='3D')} onClick={()=>three(k==='3D')}>{k}</button>)}
     {svg&&<button onClick={()=>download(id+'-structure.svg',svg,'image/svg+xml')}>Save SVG</button>}</div>
     {spin
       ? geoErr?<p role="alert">{geoErr}</p>:geometry?<Molecule model={geometry}/>:<p>Generating coordinates…</p>
       : svgErr?<p role="alert">{svgErr}</p>:(img||<p>Loading 2D structure…</p>)}
     <div className="molCaption">{spin&&"Generated conformer · not a docking pose · "}{c.formula} · {c.sources.join(' / ')} · {c.aliases.join(' · ')}</div>
    </div>
    {tab==='Profile'?<div><h3>{c.name}</h3><div className="labMetrics">{profile(c).map(([k,v])=><div key={k}><small>{k}</small><strong>{v}</strong></div>)}</div>
     <p><b>Lipinski · </b>{c.eligible?c.flags.length?c.flags.join(' · '):'No threshold violations':'Whole mixture · rule interpretation withheld'}</p>
     <small>MW 500 · cLogP 5 · HBD 5 · HBA 10. Drug-likeness is a screening heuristic.</small>
     <details><summary>Canonical SMILES</summary><code>{c.smiles}</code></details></div>:<div><h3>Rule-based screening only · No validated predictions</h3><Signals c={c}/><small>Exploratory screens only. No clinical or safety inference.</small></div>}
   </div>}
   {tab==='Compare'&&c&&<><h3>Fingerprint similarity</h3><p>2048-bit Morgan fingerprints, radius 2 · Tanimoto against {c.name}. Similarity is not pharmacological equivalence.</p>
     <div className="labTools"><label>Minimum {threshold.toFixed(2)} <input type="range" min="0" max="1" step=".05" value={threshold} onChange={e=>setThreshold(+e.target.value)}/></label>
     <button onClick={()=>download(id+'-comparison.json',JSON.stringify({reference:c.smiles,rdkit:data.rdkit,rows:visible},null,2),'application/json')}>Save comparison</button></div>{table}</>}

   {tab==='Targets'&&<><h3>Target evidence</h3><p>Direct protein, target and gene neighbors ranked by distinct connected structures. Counts measure coverage, not binding strength or causality. Results are capped at 100.</p>
     {!data.targets.length&&<div className="labEmpty">No direct compound-to-target links in the structure set.</div>}
     {data.targets.map(x=><article key={x.uid}><strong>{x.name} · {x.ids.length} structures</strong><small><RecordLink uid={x.uid}/> · {x.organism}</small>
       <div className="labTools">{x.ids.map(i=><button key={i} onClick={()=>{select(i);show('Profile')}}>{compounds[i].name}</button>)}</div></article>)}</>}
   {tab==='Literature'&&<><h3>Literature and citations</h3><p>Send the search term “{query}” to Europe PMC for up to 15 title and abstract matches. Check relevance and primary sources before citation.</p>
    <div className="labTools"><button disabled={loading} onClick={searchPapers}>{loading?'Searching…':'Search Europe PMC'}</button>
    {papers&&<input aria-label="Filter papers" placeholder="Filter titles, journals, DOI" value={term} onChange={e=>filter(e.target.value)}/>}
    {!!listed.length&&<button onClick={()=>download(id+'.ris',listed.map(p=>['TY  - JOUR','TI  - '+p.title,...p.authors.split(', ').map(a=>'AU  - '+a),'PY  - '+p.year,'JO  - '+p.journal,'DO  - '+p.doi,'UR  - '+p.link,'ER  - '].join('\r\n')).join('\r\n\r\n'),'application/x-research-info-systems')}>Export RIS</button>}</div>
    <p role="status">{litError||(papers?listed.length+' results':'')}</p>{references(listed)}</>}
   {tab==='Report'&&c&&<div className="runPaper">
    <button className="printBtn" disabled={!svg&&!svgErr} onClick={()=>window.print()}>Print / Save PDF</button>
    <h2>Structure report · {c.name}</h2>
    <p>Original search · {query} · Run {id}</p>
    <p>{c.formula} · {c.sources.join(' · ')}</p>
    <p>Canonical isomeric SMILES · <code>{c.smiles}</code></p>
    {img||<p role="status">{svgErr?'2D diagram unavailable. See SMILES above.':'Loading 2D structure…'}</p>}
    <section aria-label="Direct target associations">
      <h3>Direct associations for this structure</h3>
      {c.direct_targets===undefined?<p role="alert">Target data unavailable. Check the original graph.</p>:
       c.direct_targets.length===0?<p>No direct target, protein or gene links recorded for this structure in this run. Activity remains unknown.</p>:<>
        <p>{c.direct_targets.length} linked record{c.direct_targets.length===1?'':'s'} · Distinct IDs may describe the same biological target. Links alone do not establish binding or efficacy.</p>
        {c.direct_targets.map(t=><article key={t.uid}>
          <strong>{t.name}</strong> · {t.organism||'Organism missing'}
          <small><RecordLink uid={t.uid}/></small>
          {t.links.map(link=><small key={JSON.stringify(link)}>{link.source} · {link.relation||'Relationship type missing'}</small>)}
        </article>)}
       </>}
    </section>
    <p><strong>{partial||data.capped>0?'Partial coverage · ':''}Run scope</strong> · {compounds.length} retained structures · {data.skipped-data.capped} missing or invalid rows · {data.capped} rows over the 40-structure limit. Only recorded direct links are shown.</p>
    <h3>Rule-based ADMET screen</h3><Signals c={c}/>
    <h3>Similarity comparison across the run</h3>
    <p>{visible.length} of {compounds.length} retained structures, including the reference. Similarity does not establish a shared target.</p>
    {table}
    <h3>Methods and limitations</h3><p>RDKit {data.rdkit} · Canonical isomeric SMILES with exact deduplication. No salt stripping or tautomer standardization. Morgan radius 2, 2048 bits, Tanimoto ≥ {threshold.toFixed(2)}. RDKit Crippen logP, Lipinski counts and TPSA. Veber screen (PMID 12036371). Approximate Clark logBB = 0.152 cLogP − 0.0148 TPSA + 0.139 (PMID 10430548). Carboxylate mass screen extrapolated from human anions (PMC2758117). Structural alerts are not measured ADMET. Verify all source records.</p>
    {!!listed.length&&<><h3>Literature for the original search</h3><p>Europe PMC results for “{query}”. Verify relevance to the selected structure.</p>{references(listed)}</>}
   </div>}
  </div>
 </section>;
}
