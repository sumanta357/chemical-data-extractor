'use client';

import { useEffect, useState } from 'react';
import { authHeaders } from '@/lib/billing';

export default function RunRecord({ id }: { id: string }) {
  const base = '/api/search/' + encodeURIComponent(id);
  const [draft, setDraft] = useState<{ project: string; note: string } | null>(null);
  const [message, setMessage] = useState('');
  const [saving, setSaving] = useState(false);
  useEffect(() => {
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
  }, [base]);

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
      const res = await fetch(base+'/receipt', {headers: await authHeaders()});
      if (!res.ok) throw Error();
      const url=URL.createObjectURL(new Blob([JSON.stringify(await res.json(), null, 2)],{type:'application/json'}));
      const a=document.createElement('a');
      a.href=url;
      a.download='run-'+id+'.json';
      a.click();
      setTimeout(()=>URL.revokeObjectURL(url), 5000);
      setMessage('Run record prepared.');
    } catch {setMessage('Run record unavailable. The original graph files may have expired.');}
  }
  const field='mt-1 w-full rounded-md border border-line bg-surface p-2 text-sm text-fg';
  return <details className="mt-3 rounded-lg border border-line bg-surface-2 px-4 py-3 text-sm">
    <summary className="cursor-pointer font-semibold text-fg">Research notebook · Methods and files</summary>
    <p className="mt-2 text-xs leading-5 text-fg-muted">Keep the original CSVs alongside the run record. It includes the query, depth, time, row counts and SHA-256 checksums before filtering. Live databases change. Missing links do not establish absence.</p>
    <button type="button" onClick={download} className="my-3 rounded-md border border-accent bg-accent-soft px-3 py-2 font-medium text-accent">Download run record · JSON</button>
    {draft && <fieldset disabled={saving} className="grid gap-3 border-t border-line pt-3">
      <label>Private project<input className={field} maxLength={80} value={draft.project} onChange={e=>{setDraft({...draft,project:e.target.value});setMessage('Unsaved changes');}} /></label>
      <label>Research notes<textarea className={field} rows={3} maxLength={2000} value={draft.note} onChange={e=>{setDraft({...draft,note:e.target.value});setMessage('Unsaved changes');}} /></label>
      <button type="button" className="justify-self-start rounded-md bg-accent px-4 py-2 font-semibold text-white" onClick={save}>{saving?'Saving…':'Save project and notes'}</button>
    </fieldset>}
    <p role="status" className="mt-2 text-xs text-fg-muted">{message}</p>
  </details>;
}
