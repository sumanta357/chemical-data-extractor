import { NextRequest, NextResponse } from 'next/server';
import { getSearchCloudLink, getSearchOwnership } from '@/lib/search-engine';
import { requestOwnsSearch } from '@/lib/search-owner';

export const dynamic = 'force-dynamic';

/**
 * A fresh download link for a search's Google Cloud Storage archive.
 *
 * Mirrors `GET /api/search/{id}/cloud-link` in python-api/app.py. The panel's
 * "Download archive" button called this path, but the Next app had no route for
 * it, so the button always failed with a 404. Owner-scoped like export-link.
 */
export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  const ownership = getSearchOwnership(params.id);
  if (!ownership) {
    return NextResponse.json({ detail: 'Search not found' }, { status: 404 });
  }
  if (!ownership.hosted && !requestOwnsSearch(request, ownership.ownerKey)) {
    return NextResponse.json({ detail: 'Search not found' }, { status: 404 });
  }

  const link = await getSearchCloudLink(params.id, request.headers.get('authorization'));
  if (!link) {
    return NextResponse.json(
      {
        detail:
          'This search has no archived copy, or cloud storage is unavailable right now. Use the direct downloads.',
      },
      { status: 404 }
    );
  }

  return NextResponse.json({ search_id: params.id, ...link });
}
