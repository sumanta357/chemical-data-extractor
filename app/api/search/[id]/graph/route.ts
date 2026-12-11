import { NextRequest, NextResponse } from 'next/server';
import fs from 'fs';
import path from 'path';
import { getSearch } from '@/lib/search-engine';
import { buildGraph } from '@/lib/graph';

export const dynamic = 'force-dynamic';

/**
 * Nodes and edges for the interactive graph panel.
 *
 * The hosted engine already serves this endpoint, so a hosted search is
 * proxied. A local search has no Python process behind Next, so the export
 * CSVs are read directly with the same shape.
 */
export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  const searchId = params.id;
  const state = await getSearch(searchId);

  if (!state) {
    return NextResponse.json({ detail: 'Search not found' }, { status: 404 });
  }

  if (state.remote_engine_url && state.remote_search_id) {
    const headers: Record<string, string> = {};
    const auth = request.headers.get('authorization');
    if (auth) headers.authorization = auth;

    try {
      const res = await fetch(
        `${state.remote_engine_url}/api/search/${state.remote_search_id}/graph`,
        { headers, signal: AbortSignal.timeout(60_000) }
      );
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        return NextResponse.json(
          { detail: body?.detail || 'Graph data not available yet' },
          { status: res.status }
        );
      }
      return NextResponse.json(body);
    } catch {
      return NextResponse.json(
        { detail: 'Could not reach the search engine' },
        { status: 502 }
      );
    }
  }

  if (state.status !== 'completed') {
    return NextResponse.json(
      { detail: 'Graph data is ready when the search finishes' },
      { status: 409 }
    );
  }

  const exportDir = state.export_dir;
  if (!exportDir) {
    return NextResponse.json(
      { detail: 'Graph data not available yet' },
      { status: 404 }
    );
  }

  const nodesFile = path.join(exportDir, 'nodes.csv');
  const edgesFile = path.join(exportDir, 'edges.csv');

  try {
    if (!fs.existsSync(nodesFile) || !fs.existsSync(edgesFile)) {
      return NextResponse.json(
        { detail: 'Graph data not available yet' },
        { status: 404 }
      );
    }
    const graph = buildGraph(
      fs.readFileSync(nodesFile, 'utf8'),
      fs.readFileSync(edgesFile, 'utf8')
    );
    return NextResponse.json(graph);
  } catch {
    return NextResponse.json(
      { detail: 'Could not read the graph files' },
      { status: 500 }
    );
  }
}
