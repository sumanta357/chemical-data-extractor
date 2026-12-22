'use client';

import { useEffect, useState } from 'react';
import { authHeaders } from '@/lib/billing';

type Coverage = {
  relations: Record<string, number>;
  measurements: { endpoint: string; unit: string; rows: number }[];
  pchembl_rows: number;
  incomplete_values: number;
};

export default function RunRecord({ id,receiptOnly=false }: { id:string;receiptOnly?:boolean }) {
  const base = '/api/search/' + encodeURIComponent(id);
  const [draft, setDraft] = useState<{ project: string; note: string } | null>(null);
  const [message, setMessage] = useState('');
  const [saving, setSaving] = useState(false);
  const [record, setRecord] = useState<{coverage: Coverage} | null>(null);
  const [recordError, setRecordError] = useState(false);
  useEffect(() => {
    const ctl = new AbortController();
    async function loadRecord() {
      const res = await fetch(base+'/receipt', {headers: await authHeaders(), signal:ctl.signal});
      if (!res.ok) throw Error();
      setRecord(await res.json());
    }
    loadRecord().catch(()=>{if (!ctl.signal.aborted) setRecordError(true);});
    return ()=>ctl.abort();
  },[base]);
  useEffect(() => {
    if (receiptOnly) return;
    const controller = new AbortController();
    async function load() {
      const headers = await authHeaders();
      const res = await fetch(base+'/annotation', {headers, signal:controller.signal});
      if (res.status === 404 || res.status === 401) {
        setMessage('Private notes require an account-owned search.');
        return;
      }
      if (!res.ok) throw Error();
      const data = await res.json();
      if (!controller.signal.aborted) setDraft(data);
    }
    load().catch(() => { if (!controller.signal.aborted) setMessage('Notes unavailable. Reopen this search to retry.'); });
    return () => controller.abort();
  }, [base,receiptOnly]);

  async function save() {
    setSaving(true);
    try {
      const res = await fetch(base+'/annotation', {
        method:'PUT', headers:{'Content-Type':'application/json', ...await authHeaders()},
        body:JSON.stringify(draft),
      });
      if (!res.ok) throw Error();
      setMessage('Saved to your history.');
    } catch { setMessage('Save failed. Your edits are still here.'); }
    finally { setSaving(false); }
  }
  async function download() {
    try {
      if (!record) return;
      const url=URL.createObjectURL(new Blob([JSON.stringify(record, null, 2)],{type:'application/json'}));
      const a=document.createElement('a');
      a.href=url;
      a.download='run-'+id+'.json';
      a.click();
      setTimeout(()=>URL.revokeObjectURL(url), 5000);
      setMessage('Run record prepared.');
    } catch {setMessage('Run record unavailable. The original graph files may have expired.');}
  }
  const field='mt-1 w-full rounded-md border border-line bg-surface p-2 text-sm text-fg';
  const coverage=record?.coverage;
  const counts=Object.entries(coverage?.relations ?? {});
  const total=counts.reduce((sum,[,n])=>sum+n,0);
  const receipt=record?<button type="button" onClick={download} className="my-3 rounded-md border border-accent bg-accent-soft px-3 py-2 font-medium text-accent">Download run receipt · JSON</button>:null;
  if(receiptOnly)return <div className="text-sm">{receipt??(recordError?'Receipt unavailable.':'Checking receipt…')}<span role="status">{message}</span></div>;
  return <section aria-label="Evidence coverage and notebook" className="mt-4 text-sm">
    <h3 className="font-semibold">Evidence coverage · Full export</h3>
    {coverage ? <>
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        {counts.slice(0,6).map(([kind,n])=><div className="min-w-0" key={kind}>
          <div className="flex justify-between gap-3 text-xs"><span className="break-all">{kind.replaceAll('_',' ')}</span><b>{n}</b></div>
          <div className="mt-1 h-1.5 rounded-full bg-surface-2"><div className="h-full rounded-full bg-accent" style={{width:(100*n/total)+'%'}} /></div>
        </div>)}
      </div>
      {counts.length>6 && <p className="mt-2 text-xs">Six most frequent relations shown. Download the record for all types.</p>}
      <p className="mt-3 text-xs leading-5 text-fg-muted">
        {coverage.pchembl_rows} rows with numeric pChEMBL. {coverage.incomplete_values} activity values missing a unit, endpoint or valid number.
        {coverage.measurements.length===0 && !coverage.pchembl_rows
          ? ' No quantitative activity evidence for a potency ranking in these files.'
          : ' Check target, assay conditions and qualifiers before comparing values.'}
      </p>
      {coverage.measurements.map(m=><span key={JSON.stringify([m.endpoint,m.unit])} className="mr-3 text-xs">{m.endpoint} ({m.unit}) · {m.rows} rows</span>)}
    </> : <p role="status">{recordError?'Original graph files unavailable. Reopen the run to retry.':'Checking graph files…'}</p>}
    <div className="mt-3 rounded-lg border border-line bg-surface-2 px-4 py-3 text-sm">
    <h3 className="font-semibold text-fg">Research notebook · Methods and files</h3>
    <p className="mt-2 text-xs leading-5 text-fg-muted">Keep original CSVs with the query, depth, time and unfiltered counts in the receipt. SHA-256 checksums verify files. Live databases change. Missing links do not establish absence.</p>
    {receipt}
    {draft && <fieldset disabled={saving} className="grid gap-3 border-t border-line pt-3">
      <label>Private project<input className={field} maxLength={80} value={draft.project} onChange={e=>{setDraft({...draft,project:e.target.value});setMessage('Unsaved changes');}} /></label>
      <label>Private run notes<textarea className={field} rows={3} maxLength={2000} value={draft.note} onChange={e=>{setDraft({...draft,note:e.target.value});setMessage('Unsaved changes');}} /></label>
      <button type="button" className="justify-self-start rounded-md bg-accent px-4 py-2 font-semibold text-white" onClick={save}>{saving?'Saving…':'Save project and notes'}</button>
    </fieldset>}
    <p role="status" className="mt-2 text-xs text-fg-muted">{message}</p>
  </div></section>;
}
