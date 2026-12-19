'use client';

import { useState, useEffect, useRef, useCallback } from 'react';
import DiscoveryLab from '@/components/DiscoveryLab';
import Evidence,{Projects} from '@/components/Evidence';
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
  const [accountOpen, setAccountOpen] = useState(false);
  const [viewer, setEntitlement] = useState<Entitlement | null>(null);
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
  const [callbackUnusable, setCallbackUnusable] = useState(false);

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
          if (status.status === 'completed') {
            void getMe().then((r) => setEntitlement(r.entitlement)).catch(() => {});
          }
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

  const handleSearch = useCallback(
    async (query: string, queryType: string, hops: number) => {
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

  const hasResults =
    search?.status === 'completed' && (search.export_files?.length ?? 0) > 0;

  // Placed after every hook so none can be skipped by the early return. The
  // panel bootstraps the Supabase client itself, which is what lets it read
  // the session out of the confirmation link. This renders for either entry
  // point: the dashboard Redirect URL (/?confirmed=1) and the dedicated
  // /confirm-email path when it has been added there.
  const fromConfirmationLink =
    fromAuthCallback || fromSiteUrlConfirmation;

  if (fromConfirmationLink && !callbackUnusable) {
    return (
      <div className="flex min-h-screen flex-col">
        <SiteHeader current="app" />

        <main className="flex flex-1 items-center justify-center px-4 py-12">
          <ConfirmEmailPanel onNoSession={() => setCallbackUnusable(true)} />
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
        <details className="mb-4 panel p-3"><summary className="cursor-pointer font-semibold">Public example · Tubulin colchicine site · View evidence and download Excel</summary><Evidence /></details>
        {viewer?.signed_in&&<Projects key={viewer.user_id} />}
        {/* Workspace header. Left-aligned and short: this is a tool, so the
            query box and the results stay within one screen of the top. */}
        <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
          <div className="min-w-0">
            <p className="eyebrow">Research workspace</p>
            <h1 className="mt-1 text-[24px] font-semibold leading-tight tracking-tight text-fg sm:text-[27px]">
              Knowledge graph explorer
            </h1>
            <p className="mt-1.5 max-w-2xl text-sm leading-relaxed text-fg-muted">
              One query expands across chemistry, proteomics and pathway sources;
              the assembled graph, its verdict and every export land here.
            </p>
          </div>
          <ul className="flex flex-wrap items-center gap-1.5 text-[11px] text-fg-subtle">
            {['Up to 4 hops', '19 sources', '15 export formats'].map((chip) => (
              <li
                key={chip}
                className="rounded-md border border-line bg-surface px-2 py-1 font-medium"
              >
                {chip}
              </li>
            ))}
          </ul>
        </div>

        {activeTab === 'search' && (
          <div className="mt-6 grid grid-cols-1 items-start gap-5 lg:grid-cols-12">
            {/* Query + assistant column */}
            <div className="space-y-4 lg:col-span-4 lg:sticky lg:top-[4.5rem] 2xl:col-span-3">
              <SearchForm onSearch={handleSearch} isRunning={isRunning} />
              <AIAssistant
                searchId={search && search.search_id !== 'error' ? search.search_id : null}
                query={search?.query ?? null}
              />
            </div>

            {/* Output column */}
            <div className="space-y-4 lg:col-span-8 2xl:col-span-9">
              {hasResults && viewer?.signed_in && <DiscoveryLab key={"lab"+viewer.user_id+search!.search_id} id={search!.search_id} query={search!.query} />}
              {hasResults && <ResultsView key={search!.search_id} search={search!} />}
              {search ? (
                <ProgressView search={search} logLines={logLines} />
              ) : (
                <div className="panel px-5 py-7 sm:px-7 sm:py-8">
                  <p className="eyebrow">No search open</p>
                  <h2 className="mt-1 text-lg font-semibold text-fg">
                    Start from a target or a compound
                  </h2>
                  <p className="mt-1.5 max-w-prose text-sm leading-relaxed text-fg-muted">
                    Enter a protein or compound on the left. The engine expands it
                    across every connected source, streams its progress here, then
                    opens a workspace with the network, verdict, patents and
                    exports.
                  </p>
                  <ol className="mt-5 grid gap-2 sm:grid-cols-3">
                    {[
                      {
                        n: '1',
                        title: 'Describe the entity',
                        body: 'A protein such as tubulin, or a compound such as aspirin.',
                      },
                      {
                        n: '2',
                        title: 'Choose a depth',
                        body: 'Each extra hop follows one more relationship outward.',
                      },
                      {
                        n: '3',
                        title: 'Analyse and export',
                        body: 'Inspect the network, read the verdict, download the graph.',
                      },
                    ].map((step) => (
                      <li
                        key={step.n}
                        className="rounded-lg border border-line bg-surface-2 px-3 py-2.5"
                      >
                        <span className="font-mono text-[10px] font-semibold text-accent">
                          0{step.n}
                        </span>
                        <p className="mt-1 text-xs font-medium text-fg">{step.title}</p>
                        <p className="mt-0.5 text-[11px] leading-relaxed text-fg-muted">
                          {step.body}
                        </p>
                      </li>
                    ))}
                  </ol>
                  <p className="mt-4 text-[11px] text-fg-subtle">
                    Searches run in parallel. If the engine is at its concurrency
                    limit, yours queues and starts automatically.
                  </p>
                </div>
              )}
            </div>
          </div>
        )}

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
