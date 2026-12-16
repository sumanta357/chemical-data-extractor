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
  // This response is built from local state, so the browser cookie is the
  // proof. The engine is not asked here; a hosted refresh forwards the token.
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

  return NextResponse.json({
    search_id: state.search_id,
    query: state.query,
    // Without the depth a search reopened from History rendered "-hop
    // expansion": the response carried everything except the one number the
    // header prints.
    hops: state.hops,
    query_type: state.query_type,
    status: state.status,
    progress: state.progress,
    step: state.step ?? null,
    step_total: state.step_total ?? null,
    step_label: state.step_label ?? null,
    log: state.log,
    export_files: state.export_files,
    // The durable cloud archive: without it a reopened search lost the
    // "Download archive" button and the note that the archive is kept.
    storage: state.storage ?? null,
    created_at: state.created_at,
    elapsed_seconds: state.elapsed_seconds,
    error: state.error,
  });
}
