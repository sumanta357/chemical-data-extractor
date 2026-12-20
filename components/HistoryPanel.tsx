'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { AlertIcon, ArrowRightIcon, SpinnerIcon } from '@/components/icons';
import { STATUS_LABEL, btnSecondary, cx, note, statusKey, statusPill } from '@/components/ui';
import { authHeaders } from '@/lib/billing';
import { readGuestSearches } from '@/lib/guest-history';
import type { SearchSummary } from '@/lib/types';

interface Props {
  onViewSearch: (searchId: string) => void;
}

function formatWhen(iso: string) {
  // Rows written before the engine emitted a timezone were naive UTC. A bare
  // ISO string is parsed as *local* time by the browser, so those rows showed a
  // time shifted by the viewer's UTC offset; make the UTC explicit. Values that
  // already carry an offset ("…Z", "…+05:30") are left untouched.
  const normalized = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(iso) ? iso : `${iso}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return '';
  const today = new Date();
  const sameDay = date.toDateString() === today.toDateString();
  const time = date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  return sameDay ? `Today ${time}` : `${date.toLocaleDateString()} ${time}`;
}

/*
 * Rebuild a signed-out caller's history from what this browser saved.
 *
 * The engine's list is account-scoped on purpose, so a guest search (which has
 * no owner) can never come from it. The saved copy holds the id and the query;
 * the status and file count are read live, because the stored copy goes stale
 * the moment the search finishes or its exports expire.
 */
async function loadGuestSearches(): Promise<SearchSummary[]> {
  return Promise.all(
    readGuestSearches().map(async (entry): Promise<SearchSummary> => {
      // If the live read fails the server no longer holds this search, so the
      // row says "Unavailable". Calling it "Failed" would claim the search died
      // when it may well have finished and its state was only later dropped.
      const row: SearchSummary = {
        search_id: entry.search_id,
        query: entry.query,
        status: 'unavailable',
        progress: 'Not available',
        created_at: entry.created_at,
        elapsed_seconds: null,
        file_count: 0,
      };
      try {
        // The token is sent even though a guest has none: the endpoint is
        // owner-scoped, so a caller who signed in after the guest run must be
        // able to open their own row.
        const res = await fetch(`/api/search/${encodeURIComponent(entry.search_id)}`, {
          headers: await authHeaders(),
        });
        if (!res.ok) return row;
        const data = await res.json();
        return {
          ...row,
          status: typeof data.status === 'string' ? data.status : row.status,
          progress: data.progress ?? null,
          elapsed_seconds: data.elapsed_seconds ?? null,
          file_count: Array.isArray(data.export_files) ? data.export_files.length : 0,
        };
      } catch {
        return row;
      }
    })
  );
}

/** Server rows first, then any browser-only row the server did not return. */
function mergeSearches(server: SearchSummary[], local: SearchSummary[]): SearchSummary[] {
  const known = new Set(server.map((row) => row.search_id));
  return [...server, ...local.filter((row) => !known.has(row.search_id))]
    .sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''))
    .slice(0, 20);
}

export default function HistoryPanel({ onViewSearch }: Props) {
  const [page,setPage]=useState(0);
  const [hasNext,setHasNext]=useState(false);
  const [searches, setSearches] = useState<SearchSummary[]>([]);
  const [filter,setFilter] = useState('');
  const visible = searches.filter(s => [s.query,s.project,s.status,s.search_id].join(' ').toLowerCase().includes(filter.trim().toLowerCase()));
  const [hasLocal, setHasLocal] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Only one list load may be in flight, and only the newest answer may
  // replace the rows. The auto-refresh used to stack requests on a slow link,
  // and an older answer could then overwrite a newer one.
  const loadSeqRef = useRef(0);
  const loadInFlightRef = useRef(false);

  const load = useCallback(async (silent = false) => {
    if (silent && loadInFlightRef.current) return;
    const seq = ++loadSeqRef.current;
    loadInFlightRef.current = true;
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      // The list is scoped to the caller's account, so it must carry their
      // token. Without it the engine answers [] and every signed-in user's
      // history is silently replaced by "No searches yet".
      const res = await fetch('/api/searches?limit=21&offset='+page*20, { headers: await authHeaders() });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const rows: SearchSummary[] = await res.json();
      // A signed-out caller gets [] from the engine, because that list is
      // account-scoped. Add the rows this browser saved when those searches
      // started, so a guest can open a search again after a reload.
      const local = page===0 ? await loadGuestSearches() : [];
      if (seq !== loadSeqRef.current) return;
      setHasLocal(local.length > 0);
      setHasNext(rows.length>20);
      setSearches(mergeSearches(rows.slice(0,20), local));
    } catch {
      if (seq !== loadSeqRef.current) return;
      if (!silent) setError('The server did not answer.');
    } finally {
      if (seq === loadSeqRef.current) {
        loadInFlightRef.current = false;
        if (!silent) setLoading(false);
      }
    }
  }, [page]);

  useEffect(() => {
    void load();
  }, [load]);

  // A row that is still queued or running must update on its own. The panel
  // loaded the list once, so a search seen here stayed "Running" even after
  // it finished. Poll while any row is active, and stop when none is.
  const hasActive = searches.some(
    (s) => s.status === 'queued' || s.status === 'running'
  );
  useEffect(() => {
    if (!hasActive) return;
    const timer = setInterval(() => void load(true), 3000);
    return () => clearInterval(timer);
  }, [hasActive, load]);

  return (
    <section aria-labelledby="history-heading">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id="history-heading" className="text-base font-semibold text-fg">
          Search history
        </h2>
        <p className="text-xs text-fg-subtle">
          Page {page+1} · Newest first · Filters apply to this page
        </p>
      </div>

      {loading && (
        <div
          className="panel mt-4 flex items-center justify-center gap-2.5 py-16 text-sm text-fg-muted"
          role="status"
        >
          <SpinnerIcon className="h-4 w-4 animate-spin-slow" />
          Loading your searches…
        </div>
      )}

      {(page>0||hasNext)&&<nav aria-label="History pages" className="mt-3 flex gap-2">
        <button className={btnSecondary} disabled={!page||loading} onClick={()=>setPage(page-1)}>Previous</button>
        <button className={btnSecondary} disabled={!hasNext||loading} onClick={()=>setPage(page+1)}>Next</button>
      </nav>}
      {!loading && error && (
        <div className="panel mt-4 p-5" role="alert">
          <div className="flex items-start gap-2">
            <AlertIcon className="mt-px h-4 w-4 shrink-0 text-danger" />
            <div>
              <p className="text-sm font-medium text-fg">
                Could not load your search history
              </p>
              <p className="mt-1 text-sm text-fg-muted">
                {error} If you are signed in, try again — and check your
                connection if it keeps failing.
              </p>
              <button type="button" onClick={() => void load()} className={`${btnSecondary} mt-3`}>
                Try again
              </button>
            </div>
          </div>
        </div>
      )}

      {!loading && !error && searches.length === 0 && (
        <div className="panel mt-4 px-5 py-12 text-center">
          <p className="text-sm font-medium text-fg">No searches yet</p>
          <p className="mx-auto mt-1.5 max-w-sm text-sm text-fg-muted">
            Searches you run are listed here with their status, runtime and
            export count. Run one from the Search tab to get started.
          </p>
        </div>
      )}

      {!loading && !error && searches.length > 0 && (
        <div className="mt-4">
          <div className="grid gap-3 rounded-lg border border-line bg-surface p-4 sm:grid-cols-3">
            <label className="sm:col-span-2 text-sm font-medium">Filter recent research
              <input type="search" className="mt-1 block w-full rounded-md border border-line bg-surface-2 px-3 py-2" value={filter} onChange={e=>setFilter(e.target.value)} placeholder="Query, project, status or run ID" />
            </label>
            <p className="self-center text-sm text-fg-muted" role="status">{visible.length} matches · {visible.filter(s=>s.status==='completed').length} completed</p>
          </div>
        </div>
      )}
      {!loading && !error && visible.length > 0 && (
        <ul className="mt-4 space-y-2">
          {visible.map((s) => {
            const key = statusKey(s.status);
            return (
              <li key={s.search_id}>
                <button
                  type="button"
                  onClick={() => onViewSearch(s.search_id)}
                  className="group flex w-full items-center gap-3 rounded-lg border border-line bg-surface px-4 py-3 text-left transition-colors hover:border-line-strong hover:bg-surface-2"
                >
                  <span className="min-w-0 flex-1">
                    <span className="flex flex-wrap items-center gap-2">
                      <span className="truncate text-sm font-medium text-fg">
                        {s.project && <span className="mr-2 text-accent">{s.project} /</span>}{s.query}
                      </span>
                      <span className={statusPill(s.status)}>{STATUS_LABEL[key]}</span>
                    </span>
                    <span className="mt-1 block truncate font-mono text-[11px] text-fg-subtle">
                      {s.search_id} · {s.file_count}{' '}
                      {s.file_count === 1 ? 'file' : 'files'}{s.archived?' · Archive saved':s.status==='completed'&&!s.file_count?' · Local files unavailable':''}
                      {s.elapsed_seconds != null &&
                        ` · ${s.elapsed_seconds.toFixed(1)}s`}
                    </span>
                  </span>
                  <span className="hidden shrink-0 text-xs text-fg-subtle sm:block">
                    {formatWhen(s.created_at)}
                  </span>
                  <ArrowRightIcon className="h-4 w-4 shrink-0 text-fg-subtle transition-colors group-hover:text-accent" />
                </button>
              </li>
            );
          })}
        </ul>
      )}

      {!loading && !error && searches.length > 0 && (
        <p className={cx(note('info'), 'mt-4')}>
          Download local files promptly. Default retention is 24 hours. Storage pressure can shorten it.
          Saved private shortlists are available separately.
          {hasLocal &&
            ' Searches you ran while signed out are listed from this browser only.'}
        </p>
      )}
    </section>
  );
}
