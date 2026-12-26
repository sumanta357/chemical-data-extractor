'use client';

import { useEffect, useRef, useState, type FormEvent } from 'react';
import { SearchIcon, SpinnerIcon, ArrowRightIcon } from '@/components/icons';
import { TaskIcon } from './ResearchIntro';
import {
  btnPrimary,
  cx,
  segmentItemClass,
  segmentWrap,
} from '@/components/ui';
import { authHeaders } from '@/lib/billing';

interface Props {
  task?: string;
  welcome?: boolean;
  analystToggle?: React.ReactNode;
  onSearch: (query: string, queryType: string, hops: number) => void;
  isRunning: boolean;
}

const QUERY_TYPES = [
  { value: 'auto', label: 'Auto' },
  { value: 'protein', label: 'Protein' },
  { value: 'ligand', label: 'Ligand' },
] as const;

const HOPS = [1, 2, 3, 4] as const;

/* What one more hop buys you. Shown as the helper under the depth control
   because it is the only genuinely non-obvious choice on this screen. */
const HOP_NOTES: Record<number, string> = {
  1: 'Follow direct record links, such as a compound linked to a protein.',
  2: 'One step further — e.g. Aspirin → COX-1 → prostaglandin pathway.',
  3: 'Deep network — e.g. adds pathway-associated diseases.',
  4: 'Follow up to four links. Coverage depends on the sources and run limits.',
};

/* One line per depth for the card header: what it adds, not how it is built. */
const HOP_SCOPE: Record<number, string> = {
  1: 'Direct links',
  2: 'Plus pathway partners',
  3: 'Plus linked targets',
  4: 'Up to four hops',
};

function formatDuration(seconds: number): string {
  if (seconds < 90) return `${Math.round(seconds)}s`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min`;
  return `${(seconds / 3600).toFixed(1)} h`;
}

export default function SearchForm({ onSearch, isRunning, task, welcome, analystToggle }: Props) {
  const [expanded, setExpanded] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const examples = task==='Find molecules' ? ['EGFR','Tubulin','CHEMBL203']
    : task==='Explore pathways' ? ['EGFR','P00533'] : ['Aspirin','EGFR','Tubulin'];
  const [query, setQuery] = useState('');
  const [queryType, setQueryType] = useState('auto');
  useEffect(()=>{setQueryType(task==='Find molecules'?'protein':'auto')},[task]);
  const [hops, setHops] = useState(1);
  /*
   * Median runtime of this account's own finished searches, per depth. Shown on
   * the cards so the depth choice is informed by measurement instead of a
   * marketing number: a depth that has never been run says so.
   */
  const [measured, setMeasured] = useState<Record<number, number>>({});

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const res = await fetch('/api/searches?limit=50', {
          headers: await authHeaders(),
        });
        if (!res.ok) return;
        const rows: Array<{
          hops?: number | null;
          status?: string;
          elapsed_seconds?: number | null;
        }> = await res.json();
        if (!alive || !Array.isArray(rows)) return;

        const byHop = new Map<number, number[]>();
        for (const row of rows) {
          if (row.status !== 'completed') continue;
          const seconds = row.elapsed_seconds;
          const depth = Number(row.hops);
          if (typeof seconds !== 'number' || !Number.isFinite(seconds)) continue;
          if (!Number.isInteger(depth) || depth < 1) continue;
          byHop.set(depth, [...(byHop.get(depth) ?? []), seconds]);
        }

        const next: Record<number, number> = {};
        byHop.forEach((values, depth) => {
          const sorted = [...values].sort((a, b) => a - b);
          const mid = Math.floor(sorted.length / 2);
          next[depth] =
            sorted.length % 2 === 0
              ? (sorted[mid - 1] + sorted[mid]) / 2
              : sorted[mid];
        });
        if (alive) setMeasured(next);
      } catch {
        // Timings are a nicety; the control works without them.
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  const hasMeasured = Object.keys(measured).length > 0;

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!query.trim() || isRunning) return;
    onSearch(query.trim(), queryType, hops);
  };

  const submit = (
      <button
        type="submit"
        disabled={!query.trim() || isRunning}
        className={cx(btnPrimary, welcome?'runButton':'mt-5 w-full')}
      >
        {isRunning ? (
          <>
            <SpinnerIcon className="h-4 w-4 animate-spin-slow" />
            Running…
          </>
        ) : (
          <>
            Run search <ArrowRightIcon className="h-4 w-4" />
          </>
        )}
      </button>
  );

  return (
    <form onSubmit={handleSubmit} className={welcome?'researchForm':'panel p-5'}>
      <div className={welcome?'queryLine':''}>
      <div className={welcome?'queryBox':'mt-1'}>
        {welcome&&<SearchIcon className="h-5 w-5"/>}
        <label htmlFor="search-query" className={welcome?"sr-only":"label"}>
          Query
        </label>
        <input
          ref={input} id="search-query"
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={task==='Find molecules' ? 'Protein name or target ID' : task==='Find patents' ? 'Compound or publication number' : 'Compound, protein or ID'}
          autoComplete="off"
          spellCheck={false}
          disabled={isRunning}
          className="field"
        />
      </div>

      <div className={welcome?'typePicker':'mt-4'}>
        <span id="query-type-label" className={welcome?'sr-only':'label'}>
          Query type
        </span>
        <div
          role="group"
          aria-labelledby="query-type-label"
          className={segmentWrap}
        >
          {QUERY_TYPES.map((t) => (
            <button
              key={t.value}
              type="button"
              aria-pressed={queryType === t.value}
              onClick={() => setQueryType(t.value)}
              disabled={isRunning}
              className={segmentItemClass(queryType === t.value)}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {welcome&&submit}
      </div>
      <div className={welcome?'queryOptions':''}>
        {welcome&&<div className="suggestions"><span>Try</span>{examples.map(name=>
          <button key={name} type="button" onClick={()=>{
            setQuery(name);
            setQueryType(name==='Aspirin'?'ligand':'protein');
            input.current?.focus();
          }}>{name}</button>)}</div>}
      <div className={welcome?'depth':'mt-4'}>
        <button type="button" aria-expanded={expanded} aria-controls="hop-options" onClick={()=>setExpanded(!expanded)} className="depthToggle">{welcome&&<TaskIcon name="settings"/>}Advanced · {hops} {hops===1?'hop':'hops'}</button>
        <div id="hop-options" hidden={!expanded} className="depthOptions">
        <span id="hops-label" className="label">
          Expansion depth
        </span>
        <div
          role="group"
          aria-labelledby="hops-label"
          className="mt-1.5 grid grid-cols-2 gap-1.5"
        >
          {HOPS.map((h) => {
            const active = hops === h;
            const median = measured[h];
            return (
              <button
                key={h}
                type="button"
                aria-pressed={active}
                aria-label={`${h}-hop: ${HOP_SCOPE[h]}${
                  median != null ? `, median ${formatDuration(median)} on your runs` : ''
                }`}
                onClick={() => setHops(h)}
                disabled={isRunning}
                className={cx(
                  'rounded-lg border px-3 py-2 text-left transition-colors',
                  active
                    ? 'border-accent bg-accent-soft'
                    : 'border-line bg-surface-2 hover:border-accent/50',
                  isRunning && 'opacity-60'
                )}
              >
                <span className="flex items-baseline justify-between gap-2">
                  <span
                    className={cx(
                      'text-xs font-semibold',
                      active ? 'text-fg' : 'text-fg-muted'
                    )}
                  >
                    {h} hop{h > 1 ? 's' : ''}
                  </span>
                  <span className="shrink-0 text-[10px] tabular-nums text-fg-subtle">
                    {median != null ? formatDuration(median) : 'not run yet'}
                  </span>
                </span>
                <span className="mt-0.5 block text-[11px] leading-snug text-fg-muted">
                  {HOP_SCOPE[h]}
                </span>
              </button>
            );
          })}
        </div>
        <p className="mt-2 text-xs leading-relaxed text-fg-subtle">
          {HOP_NOTES[hops]}
        </p>
        {hasMeasured && (
          <p className="mt-1 text-[11px] leading-relaxed text-fg-subtle">
            Times are the median of your own finished searches at that depth.
          </p>
        )}
        </div>
      </div>
      {analystToggle}
      </div>
      <p className="queryNotice mt-3 text-xs text-fg-muted">Use public identifiers. Searches go to scientific databases. <a className="text-accent underline" href="/resources/#search-depth" target="_blank" rel="noreferrer">Search guide ↗</a> · <a className="link" href="/privacy/#research" target="_blank" rel="noreferrer">Privacy ↗</a></p>
      {!welcome&&submit}
    </form>
  );
}
