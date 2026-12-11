'use client';

import { useState, type FormEvent } from 'react';
import { SearchIcon, SpinnerIcon } from '@/components/icons';
import {
  btnPrimary,
  cx,
  segmentItemClass,
  segmentWrap,
} from '@/components/ui';

interface Props {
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
  1: 'Direct links only.',
  2: 'One step further.',
  3: 'Adds pathway context.',
  4: 'Deepest. Slowest.',
};

export default function SearchForm({ onSearch, isRunning }: Props) {
  const [query, setQuery] = useState('');
  const [queryType, setQueryType] = useState('auto');
  const [hops, setHops] = useState(1);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!query.trim() || isRunning) return;
    onSearch(query.trim(), queryType, hops);
  };

  return (
    <form onSubmit={handleSubmit} className="panel p-5">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="text-sm font-semibold text-fg">New search</h2>
        <span className="text-[11px] text-fg-subtle">
          {isRunning ? 'A search is running' : 'Ready'}
        </span>
      </div>

      <div className="mt-5">
        <label htmlFor="search-query" className="label">
          Query
        </label>
        <input
          id="search-query"
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="tubulin, Aspirin, EGFR…"
          autoComplete="off"
          spellCheck={false}
          disabled={isRunning}
          className="field"
        />
      </div>

      <div className="mt-4">
        <span id="query-type-label" className="label">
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

      <div className="mt-4">
        <span id="hops-label" className="label">
          Expansion depth
        </span>
        <div role="group" aria-labelledby="hops-label" className={segmentWrap}>
          {HOPS.map((h) => (
            <button
              key={h}
              type="button"
              aria-pressed={hops === h}
              onClick={() => setHops(h)}
              disabled={isRunning}
              className={segmentItemClass(hops === h)}
            >
              {h}
            </button>
          ))}
        </div>
        <p className="mt-2 text-xs text-fg-subtle">{HOP_NOTES[hops]}</p>
      </div>

      <button
        type="submit"
        disabled={!query.trim() || isRunning}
        className={cx(btnPrimary, 'mt-5 w-full')}
      >
        {isRunning ? (
          <>
            <SpinnerIcon className="h-4 w-4 animate-spin-slow" />
            Running…
          </>
        ) : (
          <>
            <SearchIcon className="h-4 w-4" />
            Run search
          </>
        )}
      </button>
    </form>
  );
}
