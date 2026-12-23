'use client';

import { useState, useEffect, useRef, useCallback } from 'react';
import Walkthrough from '@/components/Walkthrough';
import {Projects} from '@/components/Evidence';
import './lab.css';
import SearchForm from '@/components/SearchForm';
import ProgressView from '@/components/ProgressView';
import ResultsView from '@/components/ResultsView';
import HistoryPanel from '@/components/HistoryPanel';
import AIAssistant from '@/components/AIAssistant';
import AccountPanel from '@/components/AccountPanel';
import ConfirmEmailPanel from '@/components/ConfirmEmailPanel';

import { SiteFooter, SiteHeader } from '@/components/SiteChrome';
import { HistoryIcon, SearchIcon } from '@/components/icons';
import { getMe, authHeaders, type Entitlement } from '@/lib/billing';
import { rememberGuestSearch } from '@/lib/guest-history';
import type { SearchState } from '@/lib/types';

/** Drop result filter params (target, minimum pChEMBL) from the URL.
 *  ResultsView copies them into the URL for sharing; a new search or a
 *  different search opened from History must not inherit them. */
function clearResultFilters() {
  if (typeof window === 'undefined') return;
  const url = new URL(window.location.href);
  if (!url.searchParams.has('target') && !url.searchParams.has('min_pchembl')) return;
  url.searchParams.delete('target');
  url.searchParams.delete('min_pchembl');
  window.history.replaceState({}, '', url.toString());
}

export default function HomePage() {
  const [generation, reset] = useState(0);
  const owner = useRef<string | null>(null);
  const changeOwner = useCallback((next: string | null) => {
    const previous = owner.current;
    owner.current = next;
    if (previous !== null && previous !== next) {
      clearResultFilters();
      // Discard all mounted private panels and pending state on shared browsers.
      reset(n => n + 1);
    }
  }, []);
  return <Workspace key={generation} changeOwner={changeOwner} />;
}

function Workspace({ changeOwner }: { changeOwner: (id: string | null) => void }) {
  const [search, setSearch] = useState<SearchState | null>(null);
  const [logLines, setLogLines] = useState<string[]>([]);
  const [isRunning, setIsRunning] = useState(false);
  const [activeTab, setActiveTab] = useState<'search' | 'history'>('search');
  const [viewer, setEntitlement] = useState<Entitlement | null>(null);
  const [owner, allow] = useState(false);
  useEffect(()=>{
    let live=true;allow(false);
    if(viewer?.signed_in)authHeaders().then(headers=>fetch('/api/admin/access',{headers,cache:'no-store'}))
      .then(res=>{if(live)allow(res.ok)}).catch(()=>{if(live)allow(false)});
    return ()=>{live=false};
  },[viewer?.user_id,viewer?.signed_in]);
  const [newSearch,showSearch]=useState(false);
  const [task, setTask] = useState('Explore');
  useEffect(()=>{
    const pricingRedirect = () => {
      if (window.location.hash === '#pricing') window.location.replace('/pricing/');
    };
    pricingRedirect();
    window.addEventListener('hashchange',pricingRedirect);
    return () => window.removeEventListener('hashchange',pricingRedirect);
  }, []);
  const [accountOpen, setAccountOpen] = useState(false);
  const updateViewer = useCallback((next: Entitlement) => {
    changeOwner(next.signed_in ? String(next.user_id ?? 'authenticated') : null);
    setEntitlement(next);
  }, [changeOwner]);
  const pollingRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Each poller gets a token. A response that arrives after a newer poller
  // started (or after this component stopped polling) is stale and ignored.
  const pollTokenRef = useRef(0);
  // Orders user actions (a new search, opening from History, leaving the
  // page). Only the newest action may update the screen. This is separate
  // from pollTokenRef because a poller that finishes on its own bumps that
  // token, and that must not cancel a History click already in flight.
  const requestSeqRef = useRef(0);

  // Did we arrive from a Supabase auth callback (the confirmation link)?
  //
  // Read during the first render, before any effect runs, because the Supabase
  // client strips these params off the URL as soon as it exchanges them — by
  // the time an effect looked, the evidence would be gone. Checking the URL
  // itself also means an ordinary visit costs nothing: no fetch, no session
  // lookup, no change to how fast the workspace appears.
  //
  // PKCE callbacks carry ?code=; the implicit flow puts access_token in the
  // fragment. Either means "this visit is the result of an auth link".
  const [fromAuthCallback] = useState(() => {
    if (typeof window === 'undefined') return false;
    return (
      window.location.search.includes('code=') ||
      window.location.hash.includes('access_token')
    );
  });

  const [fromSiteUrlConfirmation] = useState(() => {
    if (typeof window === 'undefined') return false;
    const params = new URLSearchParams(window.location.search);
    // The default Supabase Redirect URL target is the Site URL with this query.
    // Confirmations work without any dashboard Redirect URL change when the
    // project's Site URL is the app origin and this parameter is present.
    return params.get('confirmed') === '1';
  });

  // The callback URL is not proof that the confirmation failed. If the link
  // yields no session -- a PKCE verifier from another browser, cleared storage,
  // or a link already opened once -- drop through to the ordinary page rather
  // than telling someone their verified address is invalid. They can sign in
  // there, which is exactly what they were going to do next.
  // Keep the first render identical to the static homepage. The URL flags
  // were captured above before Supabase could consume the callback.
  const [showConfirmation, setShowConfirmation] = useState(false);
  useEffect(() => {
    if (fromAuthCallback || fromSiteUrlConfirmation) setShowConfirmation(true);
  }, [fromAuthCallback, fromSiteUrlConfirmation]);

  // Stop the active poller and invalidate any request it still has in flight.
  const stopPolling = useCallback(() => {
    pollTokenRef.current += 1;
    if (pollingRef.current) clearTimeout(pollingRef.current);
    pollingRef.current = null;
  }, []);

  const startPolling = useCallback((searchId: string) => {
    // One poller per run: a second search must not leave the previous poller
    // alive, or the older id keeps overwriting the newer search's state.
    stopPolling();
    const token = pollTokenRef.current;
    const alive = () => token === pollTokenRef.current;
    let offset = 0;
    let consecutiveErrors = 0;

    const fail = (error: string, progress: string) => {
      setIsRunning(false);
      setSearch((prev) =>
        prev && prev.search_id === searchId
          ? { ...prev, status: 'failed', error, progress }
          : prev
      );
    };

    // One request at a time, and the next one is scheduled only after the
    // previous answer arrived. `setInterval` let two polls overlap, and a late
    // "running" answer could then overwrite the finished state after polling
    // had stopped — the page said "Running" for good.
    const poll = async () => {
      if (!alive()) return;
      try {
        // A search belongs to the account that started it, so a poll that does
        // not say who it is gets a 404 — which the branch below would report as
        // "the engine restarted". Every poll therefore carries the caller's
        // Supabase token, exactly as the submit that created the search did.
        const [statusRes, logRes] = await Promise.all([
          fetch(`/api/search/${searchId}`, { headers: await authHeaders() }),
          fetch(`/api/search/${searchId}/log?offset=${offset}`, {
            headers: await authHeaders(),
          }),
        ]);

        // A newer search (or the unmount) cancelled this poll while it waited:
        // its answer is stale and must not touch the screen.
        if (!alive()) return;

        if (statusRes.status === 404) {
          // The engine no longer has this job: the container was replaced while
          // it ran (deploy, free-tier recycle) or it was dropped for memory.
          // Fail honestly instead of freezing at "Queued..." forever.
          stopPolling();
          fail(
            'This search was lost because the server it was running on was restarted or recycled. Free-tier instances are replaced after a deploy or after idling, and a running search does not survive. Please run the search again.',
            'Search lost — engine restarted'
          );
          return;
        }

        if (!statusRes.ok) {
          throw new Error(`HTTP ${statusRes.status}`);
        }

        consecutiveErrors = 0;
        const status = await statusRes.json();
        if (!alive()) return;

        // A finished search never goes back to "Running". Keep the finished
        // state and its export files if a late answer disagrees.
        setSearch((prev) => {
          const finished =
            prev &&
            prev.search_id === searchId &&
            (prev.status === 'completed' || prev.status === 'failed');
          const nextFinished =
            status.status === 'completed' || status.status === 'failed';
          if (finished && !nextFinished) return prev;
          return status;
        });
        setLogLines(status.log || []);

        if (logRes.ok) {
          const logData = await logRes.json();
          if (logData.new_lines?.length > 0) {
            offset = logData.total_lines;
          }
        }

        if (status.status === 'completed' || status.status === 'failed') {
          stopPolling();
          setIsRunning(false);
          // Usage was counted server-side when the job completed — refresh the
          // header so the remaining-searches figure stays accurate.
          window.dispatchEvent(new Event('usage-changed'));
          return;
        }
      } catch {
        if (!alive()) return;
        // One failed poll (network blip, brief proxy hiccup) should not kill
        // the run — only give up after several consecutive failures.
        consecutiveErrors += 1;
        if (consecutiveErrors >= 6) {
          stopPolling();
          fail(
            'Lost contact with the search engine while running. Check your connection and run the search again.',
            'Connection lost'
          );
          return;
        }
      }
      if (alive()) {
        pollingRef.current = setTimeout(() => void poll(), 1000);
      }
    };

    void poll();
  }, [stopPolling]);

  type Identity = {accessions?:string[];id:string; kind:string; name:string; species?:string; smiles?:string; parent?:string};
  const [choice, choose] = useState<{query:string; kind:string; hops:number; options:Identity[]; status:string} | null>(null);
  const submitting = useRef(false);
  const handleSearch = useCallback(
    async (query: string, queryType: string, hops: number, resolved=false, lookupOnly=false) => {
      if (submitting.current) return;
      submitting.current = true;
      showSearch(false);
      choose(null);
      stopPolling();
      // This number makes the call stale if the user views another search or
      // starts another run before the engine answers.
      const requestSeq = ++requestSeqRef.current;
      clearResultFilters();
      setIsRunning(true);
      setLogLines([]);
      setSearch(null);

      try {
        // The engine meters this search to an account, so it must carry the
        // caller's Supabase access token.
        const auth = await authHeaders();
        if (auth.Authorization && !resolved && ['ligand','protein','auto'].includes(queryType)
            && !/^(CHEMBL[0-9]+|CID:[0-9]+|[A-Z][0-9][A-Z0-9]{3}[0-9]|[A-Z]{14}-[A-Z]{10}-[A-Z])$/i.test(query)) {
          const check = await fetch('/api/identity-options', {
            method:'POST', headers:{...auth,'Content-Type':'application/json'},
            body:JSON.stringify({query,query_type:queryType}),
          });
          if (!check.ok) throw new Error('Identity check unavailable. Retry or use an exact identifier.');
          const {options,status} = await check.json();
          if (requestSeq !== requestSeqRef.current) return;
          if (lookupOnly || options.length > 1 || status !== 'checked') {
            choose({query,kind:queryType,hops,options,status});
            setIsRunning(false);
            return;
          }
        }
        if (lookupOnly) throw new Error('Sign in again to check identities.');
        const res = await fetch('/api/search', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...auth },
          body: JSON.stringify({ query, query_type: queryType, hops }),
        });
        if (requestSeq !== requestSeqRef.current) return;
        if (!res.ok) {
          const payload = await res.json().catch(() => ({ detail: res.statusText }));
          const detail = payload?.detail;
          // The engine answers 401/402 with {message, code} when accounts or
          // plan limits are enforced — surface the message and open the panel.
          if (detail && typeof detail === 'object') {
            if (detail.code === 'quota_reached' || detail.code === 'auth_required') {
              setAccountOpen(true);
              void getMe().then((r) => setEntitlement(r.entitlement)).catch(() => {});
            }
            throw new Error(detail.message || 'Search failed to start');
          }
          throw new Error(typeof detail === 'string' ? detail : 'Search failed to start');
        }
        const data = await res.json();
        // A guest search has no owner, so /api/searches cannot list it. The
        // History tab rebuilds these rows from this browser instead. Only for
        // a caller with no token: an account already has server-side history,
        // and its query text has no reason to sit in local storage.
        if (!auth.Authorization) {
          rememberGuestSearch({
            search_id: data.search_id,
            query,
            created_at: data.created_at || new Date().toISOString(),
          });
        }
        if (requestSeq !== requestSeqRef.current) return;
        setSearch(data);
        setLogLines(data.log || []);
        startPolling(data.search_id);
      } catch (err: any) {
        if (requestSeq !== requestSeqRef.current) return;
        setSearch({
          search_id: 'error',
          query,
          query_type: queryType,
          hops,
          status: 'failed',
          progress: 'Failed to start',
          log: [err.message],
          export_files: [],
          export_dir: '',
          created_at: new Date().toISOString(),
          elapsed_seconds: null,
          error: err.message,
        });
        setIsRunning(false);
      } finally {
        submitting.current = false;
      }
    },
    [startPolling, stopPolling]
  );

  useEffect(() => {
    return () => {
      requestSeqRef.current += 1;
      stopPolling();
    };
  }, [stopPolling]);

  const handleViewSearch = useCallback(async (searchId: string) => {
    showSearch(false);
    choose(null);
    // Keep the current poller alive until this load answers: if the network
    // fails, a running search must keep updating instead of freezing. The
    // request number makes this call stale if a new search starts, another
    // History row is opened, or the page unmounts while it waits.
    const requestSeq = ++requestSeqRef.current;
    // Owner-scoped like the poll: without the token this 404s. A 404 is also
    // what the engine answers once a search is gone (restart, or the 24-hour
    // export cleanup), and its error body has no `export_files` or `log` —
    // handing that to the view crashed the page on `lines.length`. So a failed
    // load is shown as a failed run instead.
    try {
      const res = await fetch(`/api/search/${searchId}`, {
        headers: await authHeaders(),
      });
      if (requestSeq !== requestSeqRef.current) return;
      stopPolling();
      clearResultFilters();
      if (!res.ok) {
        setSearch({
          search_id: searchId,
          query: 'Search unavailable',
          query_type: 'auto',
          hops: 0,
          status: 'failed',
          progress: 'Not available',
          log: [],
          export_files: [],
          export_dir: '',
          created_at: new Date().toISOString(),
          elapsed_seconds: null,
          error:
            res.status === 404
              ? 'This search is no longer available. The server may have restarted, or its export files were deleted 24 hours after it finished.'
              : `This search could not be loaded (HTTP ${res.status}). Please try again.`,
        });
        setLogLines([]);
        setActiveTab('search');
        setIsRunning(false);
        return;
      }
      const data = await res.json();
      if (requestSeq !== requestSeqRef.current) return;
      setSearch(data);
      setLogLines(data.log || []);
      setActiveTab('search');
      // A search opened while it still works must keep updating. Without a
      // poller it showed "Running" for good, even after the job finished.
      const active = data.status === 'queued' || data.status === 'running';
      setIsRunning(active);
      if (active) startPolling(searchId);
    } catch {
      // A network blip should leave what is already on screen alone rather
      // than replacing it with a half-built state.
    }
  }, [startPolling, stopPolling]);

  const tabs = (
    <>
      {(
        [
          { id: 'search', label: 'Search', Icon: SearchIcon },
          { id: 'history', label: 'History', Icon: HistoryIcon },
        ] as const
      ).map(({ id, label, Icon }) => {
        const active = activeTab === id;
        return (
          <button
            key={id}
            type="button"
            onClick={() => setActiveTab(id)}
            aria-current={active ? 'page' : undefined}
            className={`inline-flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1.5 text-sm font-medium transition-colors sm:px-2.5 ${
              active
                ? 'bg-surface-3 text-fg'
                : 'text-fg-muted hover:bg-surface-2 hover:text-fg'
            }`}
          >
            <Icon className="h-4 w-4" />
            {label}
          </button>
        );
      })}
    </>
  );

  const hasResults = search?.status === 'completed';

  // Placed after every hook so none can be skipped by the early return. The
  // panel bootstraps the Supabase client itself, which is what lets it read
  // the session out of the confirmation link. This renders for either entry
  // point: the dashboard Redirect URL (/?confirmed=1) and the dedicated
  // /confirm-email path when it has been added there.
  if (showConfirmation) {
    return (
      <div className="flex min-h-screen flex-col">
        <SiteHeader current="app" />

        <main className="flex flex-1 items-center justify-center px-4 py-12">
          <ConfirmEmailPanel onNoSession={() => setShowConfirmation(false)} />
        </main>

        <SiteFooter />
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col">
      <SiteHeader
        current="app"
        nav={tabs}
        accountSlot={
          <AccountPanel
            open={accountOpen}
            onOpen={() => setAccountOpen(true)}
            onClose={() => setAccountOpen(false)}
            onChange={updateViewer}
          />
        }
      />

      <main className="mx-auto w-full max-w-content flex-1 px-4 py-7 sm:px-6 sm:py-9">
        {owner&&<a href="/admin/academics/" className="mb-3 block text-sm text-accent underline">Academy Dashboard</a>}

        {viewer?.signed_in&&<Projects key={viewer.user_id} />}
        {activeTab==='search' && <header className="mt-3">
          <h1 className={hasResults?'sr-only':'text-2xl font-semibold text-fg'}>{hasResults?'Research results':'What are you investigating?'}</h1>
          <div role="group" aria-label="Research task" className="taskBar">
            {['Explore','Find molecules','Build QSAR dataset','Explore pathways','Find patents'].map(t=>
              <button type="button" key={t} disabled={isRunning} aria-pressed={task===t} onClick={()=>setTask(t)}>{t}</button>)}
          </div>
        </header>}

        <div hidden={activeTab !== 'search'}>
          <div className={hasResults?'mt-3 space-y-3':'mt-6 grid grid-cols-1 items-start gap-5 lg:grid-cols-12'}>
            <div className={hasResults?'flex flex-wrap items-start gap-3':'space-y-4 lg:col-span-4 lg:sticky lg:top-[4.5rem] 2xl:col-span-3'}>
              {hasResults&&<button className="panel p-3 text-sm font-semibold text-accent" aria-controls="search-form" aria-expanded={newSearch} onClick={()=>showSearch(!newSearch)}>{newSearch?'Close search':'New search'}</button>}
              <div id="search-form" hidden={hasResults&&!newSearch} className={hasResults?'order-last w-full max-w-xl':''}>
              <SearchForm task={task} onSearch={handleSearch} isRunning={isRunning} />
              {choice && <section className="panel p-4 space-y-3 break-words">
                <h2 role="status" className="font-semibold">Confirm {choice.query} · {choice.hops} hops</h2>
                <p className="text-sm">ChEMBL · {choice.status}. Matching names and synonyms from up to 75 candidates per type. Check species and structure. Choose one to run one search. No credit used yet.</p>
                {choice.options.map(o=><button key={o.kind+o.id} className="block w-full text-left text-sm text-accent underline"
                  onClick={()=>handleSearch(o.id,o.kind,choice.hops,true)}>
                  {o.kind} · {o.name} · {o.id} · {o.kind==='protein' ? o.species || 'Species unavailable' : o.smiles || 'Structure unavailable'}
                  {o.parent && ' · Parent '+o.parent}{o.accessions?.length ? ' · '+o.accessions.join(', ') : ''}
                </button>)}
                {(choice.status !== 'checked'||!choice.options.length) && <button className="block text-accent underline"
                  onClick={()=>handleSearch(choice.query,choice.kind,choice.hops,true)}>Run broad query · identity unresolved</button>}
                <button className="block underline" onClick={()=>handleSearch(choice.query,choice.kind,choice.hops,false,true)}>Check identities again · no credit</button>
                <button className="block underline" onClick={()=>choose(null)}>Cancel</button>
              </section>}
              </div>
              <details className="panel p-3 min-w-0 max-w-full open:w-full"><summary className="cursor-pointer text-sm font-semibold">Ask AI · General analyst</summary><AIAssistant
                searchId={search && search.search_id !== 'error' ? search.search_id : null}
                query={search?.query ?? null}
              /></details>
            </div>

            {/* Output column */}
            <div className="min-w-0 space-y-4 lg:col-span-8 2xl:col-span-9">
              {hasResults&&<ResultsView key={search!.search_id} search={{...search!,export_files:search!.export_files??[]}} task={task} signed={!!viewer?.signed_in}>
                <ProgressView search={search!} logLines={logLines}/>
              </ResultsView>}
              {search&&!hasResults&&<ProgressView search={search} logLines={logLines}/>}
              {!search&&!choice&&<section className="panel p-6">
                <p className="my-3 text-sm leading-6 text-fg-muted">{task==='Find molecules'?'Enter a protein name or ChEMBL target ID. Check species and assay context before selecting evidence.':task==='Build QSAR dataset'?'Start from a compound or protein. Choose one assay and review exclusions in Evidence.':task==='Explore pathways'?'Enter an accession or Reactome ID. Inspect mapped records and direct neighbors. This is pathway lookup, not enrichment.':task==='Find patents'?'Enter a compound name or publication number. Check relevance at source.':'Start with a compound, protein or identifier. Use Advanced to follow additional links. Coverage varies by source.'}</p>
              <div className="mt-5 border-t border-line pt-4">
                <p className="mb-4 text-sm leading-6">Read the guides without signing in. <a className="link" href="/resources/compound-search/">Trace an aspirin record</a> or <a className="link" href="/resources/assay-comparison/">compare assay measurements</a>.</p>
                <h2 className="font-semibold">Watch a two-hop search</h2>
                <p className="my-2 text-xs text-fg-muted">Recorded on an earlier version. The sample download shown is no longer offered. Confirm the ID, species or structure if prompted.</p>
                <p className="my-2 text-xs text-fg-muted">
                  1 · Aspirin ligand search &nbsp; 2 · Tubulin protein search
                  <br />Recorded locally with public examples. Search waits shortened.
                </p>
                <Walkthrough />
              </div>
              </section>}
            </div>
          </div>
        </div>

        {activeTab === 'history' && (
          <div className="mt-7">
            <HistoryPanel key={viewer?.user_id || 'guest'} onViewSearch={handleViewSearch} />
          </div>
        )}
      </main>

      <SiteFooter />
    </div>
  );
}
