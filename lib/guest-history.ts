/**
 * Search history for a caller with no account.
 *
 * A guest search has no owner, so the engine's `/api/searches` cannot list it:
 * that endpoint returns the caller's own rows and nothing else, on purpose.
 * Without this, a guest sees "No searches yet" right after running a search.
 * The browser remembers the id and query when the search starts; the History
 * tab then reads the live status for each one.
 */

const STORAGE_KEY = 'scigraph:guest-searches';
const LIMIT = 20;

export interface GuestSearch {
  search_id: string;
  query: string;
  created_at: string;
}

function read(): GuestSearch[] {
  if (typeof window === 'undefined') return [];
  try {
    const parsed = JSON.parse(window.localStorage.getItem(STORAGE_KEY) || '[]');
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (row): row is GuestSearch =>
        !!row &&
        typeof row.search_id === 'string' &&
        typeof row.query === 'string' &&
        typeof row.created_at === 'string'
    );
  } catch {
    return [];
  }
}

/** Save a started search, newest first. Repeating an id moves it to the top. */
export function rememberGuestSearch(entry: GuestSearch) {
  if (typeof window === 'undefined') return;
  try {
    const rows = read().filter((row) => row.search_id !== entry.search_id);
    rows.unshift(entry);
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(rows.slice(0, LIMIT)));
  } catch {
    // Private mode or a full quota. History is a convenience; the search still
    // runs, so a storage failure must not break it.
  }
}

export function readGuestSearches(): GuestSearch[] {
  return read();
}
