import { NextRequest, NextResponse } from 'next/server';
import { listSearches } from '@/lib/search-engine';
import { requestOwnsSearch } from '@/lib/search-owner';

export const dynamic = 'force-dynamic';

export async function GET(request: NextRequest) {
  const url = new URL(request.url);
  const parsed = parseInt(url.searchParams.get('limit') || '20', 10);
  // A missing, non-numeric or non-positive limit falls back to 20; a negative
  // value used to reach slice() and return almost the whole list.
  const limit = Number.isFinite(parsed) && parsed >= 1 ? Math.min(parsed, 100) : 20;

  const searches = listSearches(limit, (s) =>
    requestOwnsSearch(request, s.owner_key)
  );

  return NextResponse.json(
    searches.map((s) => ({
      search_id: s.search_id,
      query: s.query,
      hops: s.hops,
      status: s.status,
      progress: s.progress,
      created_at: s.created_at,
      elapsed_seconds: s.elapsed_seconds,
      file_count: s.export_files.length,
    }))
  );
}
