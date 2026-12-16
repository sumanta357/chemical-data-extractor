import { NextRequest, NextResponse } from 'next/server';
import { getSearch, getSearchOwnership } from '@/lib/search-engine';
import { requestOwnsSearch } from '@/lib/search-owner';

export const dynamic = 'force-dynamic';

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  const searchId = params.id;
  const ownership = getSearchOwnership(searchId);
  if (!ownership || !requestOwnsSearch(request, ownership.ownerKey)) {
    return NextResponse.json(
      { detail: 'Search not found' },
      { status: 404 }
    );
  }

  const state = await getSearch(searchId, request.headers.get('authorization'));

  if (!state) {
    return NextResponse.json(
      { detail: 'Search not found' },
      { status: 404 }
    );
  }

  const url = new URL(request.url);
  const offset = parseInt(url.searchParams.get('offset') || '0', 10);

  return NextResponse.json({
    search_id: state.search_id,
    status: state.status,
    offset,
    total_lines: state.log.length,
    new_lines: state.log.slice(offset),
  });
}
