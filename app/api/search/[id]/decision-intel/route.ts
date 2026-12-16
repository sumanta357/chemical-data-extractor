import { NextRequest, NextResponse } from 'next/server';
import { getDecisionIntel, getSearchOwnership } from '@/lib/search-engine';
import { requestMayAccessSearch } from '@/lib/search-owner';

export const dynamic = 'force-dynamic';

/**
 * The verdict bundle for a finished search.
 *
 * Mirrors `GET /api/search/{id}/decision-intel` in python-api/app.py. This
 * route was simply missing, so on the deployed app the panel's fetch hit the
 * 404 page and the IP, prior-art, MoA and toxicity blocks could never appear.
 *
 * `target` limits every block to one target node; `min_pchembl` keeps only
 * affinity measurements at or above that value.
 */
export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  const ownership = getSearchOwnership(params.id);
  if (!ownership || !requestMayAccessSearch(request, ownership)) {
    return NextResponse.json(
      { detail: 'Verdict not available for this search' },
      { status: 404 }
    );
  }

  const target = request.nextUrl.searchParams.get('target');
  const rawMin = request.nextUrl.searchParams.get('min_pchembl');
  const parsedMin = rawMin != null && rawMin !== '' ? Number(rawMin) : null;
  const minPchembl =
    parsedMin != null && Number.isFinite(parsedMin) && parsedMin >= 0 && parsedMin <= 14
      ? parsedMin
      : null;

  const intel = await getDecisionIntel(
    params.id,
    { target, minPchembl },
    request.headers.get('authorization')
  );
  if (!intel) {
    return NextResponse.json(
      { detail: 'Verdict not available for this search' },
      { status: 404 }
    );
  }
  return NextResponse.json(intel);
}
