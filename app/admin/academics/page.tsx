'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { AcademicRecord, listAcademics, authHeaders } from '@/lib/billing';
import { SiteFooter, SiteHeader } from '@/components/SiteChrome';
import { SpinnerIcon } from '@/components/icons';
import { btnPrimary, btnSecondary, cx, note } from '@/components/ui';



type SortKey =
  | 'academic_email'
  | 'institute_name'
  | 'institute_id'
  | 'phone'
  | 'academician_type'
  | 'email'
  | 'created_at'
  | 'searches_used';

const COLUMNS: { key: SortKey; label: string }[] = [
  { key: 'email', label: 'Account email' },
  { key: 'academic_email', label: 'Academic email' },
  { key: 'institute_name', label: 'Institute' },
  { key: 'institute_id', label: 'Institute ID' },
  { key: 'phone', label: 'Phone' },
  { key: 'academician_type', label: 'Type' },
  { key: 'searches_used', label: 'Searches' },
  { key: 'created_at', label: 'Joined' },
];

function Academic({deny}:{deny:()=>void}) {
  const [rows, setRows] = useState<AcademicRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [types, setTypes] = useState<string[]>([]);
  const [filters, setFilters] = useState({
    q: '',
    academic_email: '',
    institute_name: '',
    institute_id: '',
    phone: '',
    academician_type: '',
  });
  const [sort, setSort] = useState<SortKey>('created_at');
  const [order, setOrder] = useState<'asc' | 'desc'>('desc');
  const [page, setPage] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const pageSize = 25;

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params: Record<string, string> = {
        sort,
        order,
        limit: String(pageSize),
        offset: String(page * pageSize),
      };
      Object.entries(filters).forEach(([key, value]) => {
        if (value.trim()) params[key] = value.trim();
      });
      const res = await listAcademics(params);
      setRows(res.academics);
      setTotal(res.total);
      setTypes(res.academician_types);
    } catch (err: any) {
      setError(err.message || 'Could not load the directory');
      setRows([]); deny();
    } finally {
      setLoading(false);
    }
  }, [filters, order, page, sort, deny]);

  useEffect(() => {
    void load();
  }, [load]);

  const pages = Math.max(1, Math.ceil(total / pageSize));
  const summary = useMemo(
    () => `${total} academic customer${total === 1 ? '' : 's'}`,
    [total],
  );

  return (<section>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-semibold text-fg">Academic customers</h1>
            <p className="mt-0.5 text-sm text-fg-muted tabular-nums">{summary}</p>
          </div>
          <div className="flex items-center gap-2">
            {loading && (
              <span
                className="flex items-center gap-1.5 text-xs text-fg-muted"
                role="status"
              >
                <SpinnerIcon className="h-3.5 w-3.5 animate-spin-slow" />
                Loading
              </span>
            )}
          </div>
        </div>

        <section className="panel mt-5 grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 lg:grid-cols-3">
          <div className="lg:col-span-3">
            <label htmlFor="filter-q" className="label">
              Search everything
            </label>
            <input
              id="filter-q"
              value={filters.q}
              onChange={(e) => {
                setPage(0);
                setFilters({ ...filters, q: e.target.value });
              }}
              placeholder="email, institute, phone, type…"
              className="field"
            />
          </div>
          {(
            [
              ['academic_email', 'Academic email', 'filter-academic-email'],
              ['institute_name', 'Institute name', 'filter-institute'],
              ['institute_id', 'Institute ID', 'filter-institute-id'],
              ['phone', 'Phone', 'filter-phone'],
            ] as const
          ).map(([key, label, id]) => (
            <div key={key}>
              <label htmlFor={id} className="label">
                {label}
              </label>
              <input
                id={id}
                value={filters[key]}
                onChange={(e) => {
                  setPage(0);
                  setFilters({ ...filters, [key]: e.target.value });
                }}
                className="field"
              />
            </div>
          ))}
          <div>
            <label htmlFor="filter-type" className="label">
              Type of academician
            </label>
            <select
              id="filter-type"
              value={filters.academician_type}
              onChange={(e) => {
                setPage(0);
                setFilters({ ...filters, academician_type: e.target.value });
              }}
              className="field"
            >
              <option value="">All types</option>
              {types.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>
        </section>

        {error && (
          <p className={cx(note('danger'), 'mt-4')} role="alert">
            {error}
          </p>
        )}

        <div className="mt-4 overflow-x-auto rounded-lg border border-line">
          <table className="w-full text-left text-xs">
            <thead className="bg-surface-2 text-fg-muted">
              <tr>
                {COLUMNS.map((col) => (
                  <th key={col.key} scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">
                    <button
                      type="button"
                      onClick={() => {
                        setPage(0);
                        if (sort === col.key) {
                          setOrder(order === 'asc' ? 'desc' : 'asc');
                        } else {
                          setSort(col.key);
                          setOrder('asc');
                        }
                      }}
                      aria-label={`Sort by ${col.label}`}
                      className={cx(
                        'transition-colors hover:text-accent',
                        sort === col.key && 'text-fg'
                      )}
                    >
                      {col.label}
                      <span aria-hidden className="ml-1 text-accent">
                        {sort === col.key ? (order === 'asc' ? '▲' : '▼') : ''}
                      </span>
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-t border-line hover:bg-surface-2">
                  <td className="px-3 py-2.5 text-fg">
                    {row.email}
                    {!row.email_verified_at && (
                      <span className="ml-2 text-warning">unverified</span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 text-fg-muted">{row.academic_email || '—'}</td>
                  <td className="px-3 py-2.5 text-fg">{row.institute_name || '—'}</td>
                  <td className="px-3 py-2.5 text-fg-muted">{row.institute_id || '—'}</td>
                  <td className="px-3 py-2.5 text-fg-muted">{row.phone || '—'}</td>
                  <td className="px-3 py-2.5 text-fg-muted">{row.academician_type || '—'}</td>
                  <td className="px-3 py-2.5 text-fg-muted tabular-nums">{row.searches_used}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-fg-muted">
                    {row.created_at ? new Date(row.created_at).toLocaleDateString() : '—'}
                  </td>
                </tr>
              ))}
              {rows.length === 0 && !loading && (
                <tr>
                  <td colSpan={COLUMNS.length} className="px-3 py-8 text-center text-fg-subtle">
                    No academic customers match these filters.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="mt-4 flex items-center justify-between text-xs text-fg-muted">
          <span className="tabular-nums">
            Page {page + 1} of {pages}
          </span>
          <div className="flex gap-2">
            <button
              disabled={page === 0}
              onClick={() => setPage(Math.max(0, page - 1))}
              className={cx(btnSecondary, 'px-3 py-1.5 text-xs')}
            >
              Previous
            </button>
            <button
              disabled={page + 1 >= pages}
              onClick={() => setPage(page + 1)}
              className={cx(btnSecondary, 'px-3 py-1.5 text-xs')}
            >
              Next
            </button>
          </div>
        </div>
      </section>
  );
}

type Tab = 'All Users'|'Academic'|'Jobs';
type Page = {rows:Record<string,string|number|null>[];total:number};
async function admin(route:string, method='GET', body?:string){
  const response=await fetch('/api/admin/'+route,{method,body,cache:'no-store',
    headers:{...await authHeaders(),'Content-Type':'application/json'}});
  if(!response.ok)throw Error('Owner session required');
  return response.json();
}

function Directory({jobs,deny}:{jobs:boolean;deny:()=>void}){
  const [account,find]=useState(''),[plan,filter]=useState(''),[status,choose]=useState(jobs?'active':'');
  const [ownership,scope]=useState('all'),[page,go]=useState(0),[data,set]=useState<Page>();
  useEffect(()=>{
    let alive=true;
    let timer:ReturnType<typeof setTimeout>;
    async function load(){
      try{
        const params=new URLSearchParams({limit:'25',offset:String(page*25)});
        const result=jobs?await admin('jobs?'+params+'&status='+status+'&ownership='+ownership)
          :await admin('users?'+params,'POST',JSON.stringify({account,plan,status}));
        if(alive)set(result);
      }catch{if(alive){set(undefined);deny()}return}
      if(alive&&jobs)timer=setTimeout(load,15000);
    }
    set(undefined);timer=setTimeout(load,250);
    return ()=>{alive=false;clearTimeout(timer)};
  },[jobs,account,plan,status,ownership,page,deny]);
  const keys=Object.keys(data?.rows[0]||{});
  return <section className="panel p-4">
    <p className="text-sm text-fg-muted">{jobs?'This process and recent restored jobs only. Updates every 15 seconds.':'Registered application accounts. Usage includes pending searches. Ended periods require account reconciliation.'}</p>
    <div className="my-4 grid gap-3 sm:grid-cols-3" onChange={()=>go(0)}>
      {jobs?<><label>Job status<select className="field" value={status} onChange={e=>choose(e.target.value)}>{['active','queued','running','completed','failed','interrupted','all'].map(x=><option key={x}>{x}</option>)}</select></label>
      <label>Ownership<select className="field" value={ownership} onChange={e=>scope(e.target.value)}>{['all','registered','unowned'].map(x=><option key={x}>{x}</option>)}</select></label></>:<>
      <label>Account ID or email<input type="search" className="field" value={account} onChange={e=>find(e.target.value)}/></label>
      <label>Plan ID<input className="field" value={plan} onChange={e=>filter(e.target.value)}/></label>
      <label>Plan status<input className="field" value={status} onChange={e=>choose(e.target.value)}/></label></>}
    </div>
    <p role="status">{data?data.total+' records · Page '+(page+1):'Loading…'}</p>
    {!!keys.length&&<div className="my-3 overflow-auto" tabIndex={0} aria-label="Directory records"><table className="w-full whitespace-nowrap text-left text-sm">
      <thead><tr>{keys.map(k=><th key={k} scope="col" className="p-3">{k}</th>)}</tr></thead>
      <tbody>{data?.rows.map((row,i)=><tr className="border-t border-line" key={i}>{keys.map(k=><td key={k} className="p-3">{row[k]??'Unavailable'}</td>)}</tr>)}</tbody>
    </table></div>}
    <button className={btnSecondary} disabled={!page} onClick={()=>go(page-1)}>Previous</button>
    <button className={btnSecondary} disabled={!data||data.total<=(page+1)*25} onClick={()=>go(page+1)}>Next</button>
  </section>
}

export default function Academy(){
  const [allowed,set]=useState<boolean>(),[tab,select]=useState<Tab>('All Users');
  const deny=useCallback(()=>set(false),[]);
  useEffect(()=>{
    let alive=true,seq=0;
    localStorage.removeItem('scigraph_admin_token');
    const check=async()=>{
      const token=++seq;
      if(document.hidden){set(undefined);return}
      try{await admin('access');if(alive&&seq===token)set(true)}
      catch{if(alive&&seq===token)deny()}
    };
    void check();
    const changed=()=>{set(undefined);void check()};
    window.addEventListener('storage',changed);
    document.addEventListener('visibilitychange',changed);
    const timer=setInterval(check,30000);
    return ()=>{alive=false;clearInterval(timer);window.removeEventListener('storage',changed);document.removeEventListener('visibilitychange',changed)};
  },[deny]);
  return <><SiteHeader current="app"/><main className="mx-auto max-w-content px-4 py-8">
    {!allowed?<p role="status">{allowed===false?'Owner session required.':'Checking access…'} <a className="text-accent underline" href="/">Return to search</a></p>:<>
      <h1 className="text-xl font-semibold">Academy Dashboard</h1>
      <nav className="my-5 flex gap-2" aria-label="Academy views">{(['All Users','Academic','Jobs'] as const).map(k=><button className={tab===k?btnPrimary:btnSecondary} aria-pressed={tab===k} key={k} onClick={()=>select(k)}>{k}</button>)}</nav>
      {tab==='Academic'?<Academic deny={deny}/>:<Directory jobs={tab==='Jobs'} key={tab} deny={deny}/>}
    </>}
  </main><SiteFooter/></>
}
