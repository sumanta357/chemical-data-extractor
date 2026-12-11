'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertIcon, SpinnerIcon } from '@/components/icons';
import { authHeaders } from '@/lib/billing';
import type { SearchGraph } from '@/lib/graph';
import { DEFAULT_COLOR, typeColor } from '@/lib/graph';

interface Props {
  searchId: string;
}

interface SimNode {
  id: string;
  label: string;
  type: string;
  color: string;
  degree: number;
  smiles: string;
  formula: string;
  x: number;
  y: number;
  vx: number;
  vy: number;
  ax: number;
  ay: number;
  fixed: boolean;
}

interface SimLink {
  source: number;
  target: number;
  label: string;
}

const WIDTH = 1000;
const HEIGHT = 640;
/** Above this the picture is a hairball, not a network. The rest wait behind "Show all". */
const NODE_LIMIT = 140;

function typeName(type: string): string {
  return type
    .toLowerCase()
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export default function NetworkGraph({ searchId }: Props) {
  const [graph, setGraph] = useState<SearchGraph | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [query, setQuery] = useState('');
  const [showAll, setShowAll] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);
  const [view, setView] = useState({ x: 0, y: 0, k: 1 });

  const svgRef = useRef<SVGSVGElement | null>(null);
  const kickRef = useRef<() => void>(() => {});
  const posRef = useRef(new Map<string, { x: number; y: number }>());
  const nodeEls = useRef(new Map<string, SVGGElement>());
  const linkEls = useRef<SVGLineElement[]>([]);
  const simNodes = useRef<SimNode[]>([]);
  const simLinks = useRef<SimLink[]>([]);
  const alphaRef = useRef(1);
  const viewRef = useRef(view);
  const dragRef = useRef<{ id: string; pointerId: number } | null>(null);
  const panRef = useRef<{ x: number; y: number; ox: number; oy: number } | null>(null);

  useEffect(() => {
    viewRef.current = view;
  }, [view]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    (async () => {
      try {
        const res = await fetch(`/api/search/${encodeURIComponent(searchId)}/graph`, {
          headers: await authHeaders(),
        });
        const body = await res.json().catch(() => null);
        if (!res.ok) {
          throw new Error(
            (typeof body?.detail === 'string' && body.detail) ||
              'The graph is not ready for this search.'
          );
        }
        if (!cancelled) setGraph(body as SearchGraph);
      } catch (err: any) {
        if (!cancelled) setError(err?.message || 'Could not load the graph.');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [searchId]);

  const allTypes = useMemo(() => {
    const counts = new Map<string, number>();
    for (const node of graph?.nodes ?? []) {
      counts.set(node.data.type, (counts.get(node.data.type) ?? 0) + 1);
    }
    return Array.from(counts.entries()).sort((a, b) => b[1] - a[1]);
  }, [graph]);

  /** The sliced graph: type filters, name search, and the readability cap. */
  const visible = useMemo(() => {
    if (!graph) return null;

    const degree = new Map<string, number>();
    for (const edge of graph.edges) {
      degree.set(edge.data.source, (degree.get(edge.data.source) ?? 0) + 1);
      degree.set(edge.data.target, (degree.get(edge.data.target) ?? 0) + 1);
    }

    const needle = query.trim().toLowerCase();
    const candidates = graph.nodes
      .map((node) => node.data)
      .filter((node) => !hidden.has(node.type))
      .filter(
        (node) =>
          !needle ||
          node.label.toLowerCase().includes(needle) ||
          node.id.toLowerCase().includes(needle)
      );

    const ranked = [...candidates].sort(
      (a, b) => (degree.get(b.id) ?? 0) - (degree.get(a.id) ?? 0)
    );
    const kept = showAll ? ranked : ranked.slice(0, NODE_LIMIT);
    const keptIds = new Set(kept.map((node) => node.id));

    const edges = graph.edges
      .filter(
        (edge) => keptIds.has(edge.data.source) && keptIds.has(edge.data.target)
      )
      .map((edge) => edge.data);

    return {
      nodes: kept.map((node) => ({ ...node, degree: degree.get(node.id) ?? 0 })),
      edges,
      total: graph.nodes.length,
      truncated: !showAll && ranked.length > NODE_LIMIT,
    };
  }, [graph, hidden, query, showAll]);

  /* ── Simulation ──────────────────────────────────────────────────────── */

  useEffect(() => {
    if (!visible) return;

    const list = visible.nodes;
    const index = new Map(list.map((node, i) => [node.id, i]));

    // One anchor per type round a circle: clusters form naturally instead of
    // one undifferentiated cloud.
    const types = Array.from(new Set(list.map((n) => n.type)));
    const anchors = new Map<string, { x: number; y: number }>();
    types.forEach((type, i) => {
      const angle = (i / Math.max(types.length, 1)) * Math.PI * 2;
      anchors.set(type, {
        x: WIDTH / 2 + Math.cos(angle) * 240,
        y: HEIGHT / 2 + Math.sin(angle) * 190,
      });
    });

    simNodes.current = list.map((node) => {
      const anchor = anchors.get(node.type) ?? { x: WIDTH / 2, y: HEIGHT / 2 };
      // A node that is already drawn keeps its place: filtering or typing in
      // the search must not throw the whole picture away.
      const prev = posRef.current.get(node.id);
      return {
        id: node.id,
        label: node.label,
        type: node.type,
        color: node.color || typeColor(node.type),
        degree: node.degree,
        smiles: node.smiles ?? '',
        formula: node.formula ?? '',
        x: prev ? prev.x : anchor.x + (Math.random() - 0.5) * 60,
        y: prev ? prev.y : anchor.y + (Math.random() - 0.5) * 60,
        vx: 0,
        vy: 0,
        ax: prev ? prev.x : anchor.x,
        ay: prev ? prev.y : anchor.y,
        fixed: false,
      };
    });

    simLinks.current = visible.edges
      .map((edge) => ({
        source: index.get(edge.source) ?? -1,
        target: index.get(edge.target) ?? -1,
        label: edge.label || edge.relation,
      }))
      .filter((link) => link.source >= 0 && link.target >= 0);

    alphaRef.current = 1;
    let fitted = false;
    let settled = false;
    let frame = 0;
    let raf = 0;

    const paint = () => {
      const nodes = simNodes.current;
      for (const node of nodes) {
        nodeEls.current.get(node.id)?.setAttribute('transform', `translate(${node.x} ${node.y})`);
        posRef.current.set(node.id, { x: node.x, y: node.y });
      }
      const links = simLinks.current;
      for (let i = 0; i < links.length; i += 1) {
        const line = linkEls.current[i];
        if (!line) continue;
        const a = nodes[links[i].source];
        const b = nodes[links[i].target];
        line.setAttribute('x1', String(a.x));
        line.setAttribute('y1', String(a.y));
        line.setAttribute('x2', String(b.x));
        line.setAttribute('y2', String(b.y));
      }
    };

    const step = () => {
      const nodes = simNodes.current;
      const links = simLinks.current;
      const alpha = alphaRef.current;
      const n = nodes.length;

      // Repulsion only inside a 300-unit neighbourhood. "Show all" can hold
      // thousands of nodes, and a full pair loop would lock the frame.
      const CELL = 300;
      const cellKey = (cx: number, cy: number) => (cx + 4096) * 8192 + (cy + 4096);
      const grid = new Map<number, number[]>();
      for (let i = 0; i < n; i += 1) {
        const key = cellKey(Math.floor(nodes[i].x / CELL), Math.floor(nodes[i].y / CELL));
        const bucket = grid.get(key);
        if (bucket) bucket.push(i);
        else grid.set(key, [i]);
      }

      for (let i = 0; i < n; i += 1) {
        const a = nodes[i];
        const cx = Math.floor(a.x / CELL);
        const cy = Math.floor(a.y / CELL);
        for (let gx = cx - 1; gx <= cx + 1; gx += 1) {
          for (let gy = cy - 1; gy <= cy + 1; gy += 1) {
            const bucket = grid.get(cellKey(gx, gy));
            if (!bucket) continue;
            for (const j of bucket) {
              if (j <= i) continue;
              const b = nodes[j];
              let dx = b.x - a.x;
              let dy = b.y - a.y;
              let d2 = dx * dx + dy * dy;
              if (d2 < 1) {
                dx = Math.random() - 0.5;
                dy = Math.random() - 0.5;
                d2 = 1;
              }
              if (d2 > 90_000) continue;
              const force = (2_400 / d2) * alpha;
              const ux = dx / Math.sqrt(d2);
              const uy = dy / Math.sqrt(d2);
              if (!a.fixed) {
                a.vx -= ux * force;
                a.vy -= uy * force;
              }
              if (!b.fixed) {
                b.vx += ux * force;
                b.vy += uy * force;
              }
            }
          }
        }
      }

      for (const link of links) {
        const a = nodes[link.source];
        const b = nodes[link.target];
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const dist = Math.sqrt(dx * dx + dy * dy) || 1;
        const rest = 70 + Math.min(a.degree, b.degree) * 4;
        const force = ((dist - rest) / dist) * 0.055 * alpha;
        const fx = dx * force;
        const fy = dy * force;
        if (!a.fixed) {
          a.vx += fx;
          a.vy += fy;
        }
        if (!b.fixed) {
          b.vx -= fx;
          b.vy -= fy;
        }
      }

      for (const node of nodes) {
        if (node.fixed) continue;
        node.vx += (node.ax - node.x) * 0.012 * alpha;
        node.vy += (node.ay - node.y) * 0.012 * alpha;
        node.vx *= 0.82;
        node.vy *= 0.82;
        const speed = Math.hypot(node.vx, node.vy);
        if (speed > 14) {
          node.vx = (node.vx / speed) * 14;
          node.vy = (node.vy / speed) * 14;
        }
        node.x += node.vx;
        node.y += node.vy;
      }

      alphaRef.current = Math.max(0.02, alpha * 0.985);
    };

    const loop = () => {
      raf = 0;
      step();
      paint();
      frame += 1;
      if (frame === 90 && !fitted) {
        fitted = true;
        fit(viewRef, simNodes.current, setView);
      }
      if (alphaRef.current > 0.025 || dragRef.current) {
        raf = requestAnimationFrame(loop);
      } else if (!settled) {
        // The early fit framed a picture that was still growing. Frame it once
        // more now that the nodes have stopped moving.
        settled = true;
        fit(viewRef, simNodes.current, setView);
      }
    };

    raf = requestAnimationFrame(loop);
    // A settled layout stops the loop. A drag after that must wake it again,
    // or the edges stay where the node used to be.
    kickRef.current = () => {
      if (!raf) raf = requestAnimationFrame(loop);
    };
    return () => {
      cancelAnimationFrame(raf);
      kickRef.current = () => {};
    };
  }, [visible]);

  /* ── Interaction ─────────────────────────────────────────────────────── */

  const toWorld = useCallback((clientX: number, clientY: number) => {
    const svg = svgRef.current;
    if (!svg) return { x: 0, y: 0 };
    const rect = svg.getBoundingClientRect();
    const { x, y, k } = viewRef.current;
    // The viewBox is 1000 wide but the element is not: pointer pixels must be
    // converted to view units before the pan/zoom offset is applied.
    const scale = rect.width ? WIDTH / rect.width : 1;
    return {
      x: ((clientX - rect.left) * scale - x) / k,
      y: ((clientY - rect.top) * scale - y) / k,
    };
  }, []);

  const onPointerDownNode = (id: string) => (event: React.PointerEvent) => {
    event.stopPropagation();
    (event.target as Element).setPointerCapture?.(event.pointerId);
    const node = simNodes.current.find((n) => n.id === id);
    if (!node) return;
    node.fixed = true;
    dragRef.current = { id, pointerId: event.pointerId };
    setSelected(id);
    alphaRef.current = Math.max(alphaRef.current, 0.35);
    kickRef.current();
  };

  const onPointerMove = (event: React.PointerEvent) => {
    const drag = dragRef.current;
    if (drag) {
      const node = simNodes.current.find((n) => n.id === drag.id);
      if (node) {
        const point = toWorld(event.clientX, event.clientY);
        node.x = point.x;
        node.y = point.y;
        node.vx = 0;
        node.vy = 0;
        nodeEls.current.get(node.id)?.setAttribute('transform', `translate(${node.x} ${node.y})`);
      }
      return;
    }
    const pan = panRef.current;
    if (pan) {
      const rect = svgRef.current?.getBoundingClientRect();
      const scale = rect && rect.width ? WIDTH / rect.width : 1;
      setView((v) => ({
        ...v,
        x: pan.ox + (event.clientX - pan.x) * scale,
        y: pan.oy + (event.clientY - pan.y) * scale,
      }));
    }
  };

  const onPointerUp = () => {
    const drag = dragRef.current;
    if (drag) {
      const node = simNodes.current.find((n) => n.id === drag.id);
      if (node) {
        node.fixed = false;
        node.ax = node.x;
        node.ay = node.y;
      }
      dragRef.current = null;
    }
    panRef.current = null;
  };

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const rect = svg.getBoundingClientRect();
      if (!rect.width) return;
      const scale = WIDTH / rect.width;
      const { x, y, k } = viewRef.current;
      const factor = Math.exp(-event.deltaY * 0.0015);
      const next = Math.min(3.5, Math.max(0.3, k * factor));
      const mx = (event.clientX - rect.left) * scale;
      const my = (event.clientY - rect.top) * scale;
      setView({
        k: next,
        x: mx - ((mx - x) / k) * next,
        y: my - ((my - y) / k) * next,
      });
    };
    // A native listener, because React's onWheel is passive: preventDefault is
    // ignored there and the page scrolls while the graph zooms.
    svg.addEventListener('wheel', onWheel, { passive: false });
    return () => svg.removeEventListener('wheel', onWheel);
  }, [loading, error]);

  /* ── Highlighting ────────────────────────────────────────────────────── */

  const active = hovered ?? selected;

  const related = useMemo(() => {
    if (!active || !visible) return null;
    const set = new Set<string>([active]);
    for (const edge of visible.edges) {
      if (edge.source === active) set.add(edge.target);
      if (edge.target === active) set.add(edge.source);
    }
    return set;
  }, [active, visible]);

  const selectedNode = useMemo(
    () => visible?.nodes.find((node) => node.id === selected) ?? null,
    [visible, selected]
  );

  const labelThreshold = useMemo(() => {
    if (!visible || visible.nodes.length === 0) return 0;
    const degrees = visible.nodes.map((n) => n.degree).sort((a, b) => b - a);
    // Only the hubs are labelled: a label on every node is the wall of text
    // this panel is meant to replace.
    return degrees[Math.min(degrees.length - 1, 8)] ?? 0;
  }, [visible]);

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2.5 py-24 text-sm text-fg-muted" role="status">
        <SpinnerIcon className="h-4 w-4 animate-spin-slow" />
        Drawing the network…
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex items-start gap-2 px-5 py-6 text-sm text-fg-muted" role="alert">
        <AlertIcon className="mt-0.5 h-4 w-4 shrink-0 text-danger" />
        {error}
      </div>
    );
  }

  if (!visible || visible.nodes.length === 0) {
    return (
      <div className="px-5 py-12 text-center text-sm text-fg-muted">
        No nodes match these filters.
      </div>
    );
  }

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Find a node…"
          aria-label="Find a node in the graph"
          className="field h-8 w-full max-w-[13rem] py-1 text-xs"
        />
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter node types">
          {allTypes.map(([type, count]) => {
            const off = hidden.has(type);
            return (
              <button
                key={type}
                type="button"
                aria-pressed={!off}
                onClick={() =>
                  setHidden((prev) => {
                    const next = new Set(prev);
                    if (next.has(type)) next.delete(type);
                    else next.add(type);
                    return next;
                  })
                }
                className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] transition-opacity ${
                  off ? 'border-line opacity-40' : 'border-line-strong'
                }`}
              >
                <span
                  aria-hidden
                  className="h-2 w-2 rounded-full"
                  style={{ backgroundColor: typeColor(type) }}
                />
                <span className="text-fg-muted">{typeName(type)}</span>
                <span className="tabular-nums text-fg-subtle">{count}</span>
              </button>
            );
          })}
        </div>
        <div className="ml-auto flex items-center gap-1.5">
          {visible.truncated && (
            <button
              type="button"
              onClick={() => setShowAll(true)}
              className="rounded-md border border-line px-2 py-1 text-[11px] text-fg-muted hover:bg-surface-2 hover:text-fg"
            >
              All {visible.total}
            </button>
          )}
          <button
            type="button"
            onClick={() => fit(viewRef, simNodes.current, setView)}
            className="rounded-md border border-line px-2 py-1 text-[11px] text-fg-muted hover:bg-surface-2 hover:text-fg"
          >
            Fit
          </button>
        </div>
      </div>

      <div className="relative bg-sunken">
        <svg
          ref={svgRef}
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          className="block h-[440px] w-full touch-none select-none sm:h-[520px]"
          role="img"
          aria-label={`Network of ${visible.nodes.length} nodes and ${visible.edges.length} relations`}
          onPointerDown={(event) => {
            panRef.current = {
              x: event.clientX,
              y: event.clientY,
              ox: viewRef.current.x,
              oy: viewRef.current.y,
            };
            setSelected(null);
          }}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerLeave={onPointerUp}
        >
          <g transform={`translate(${view.x} ${view.y}) scale(${view.k})`}>
            {visible.edges.map((edge, i) => {
              const dim =
                related && !(related.has(edge.source) && related.has(edge.target));
              return (
                <line
                  key={`${edge.source}-${edge.target}-${i}`}
                  ref={(el) => {
                    if (el) linkEls.current[i] = el;
                  }}
                  stroke={dim ? 'rgb(var(--line) / 0.25)' : 'rgb(var(--line-strong) / 0.75)'}
                  strokeWidth={dim ? 0.6 : 1}
                  vectorEffect="non-scaling-stroke"
                />
              );
            })}

            {visible.nodes.map((node) => {
              const dim = related ? !related.has(node.id) : false;
              const radius = 4 + Math.min(11, Math.sqrt(node.degree) * 2.4);
              const showLabel = node.degree >= labelThreshold || node.id === active;
              return (
                <g
                  key={node.id}
                  ref={(el) => {
                    if (el) nodeEls.current.set(node.id, el);
                    else nodeEls.current.delete(node.id);
                  }}
                  opacity={dim ? 0.18 : 1}
                  style={{ cursor: 'grab' }}
                  onPointerDown={onPointerDownNode(node.id)}
                  onPointerEnter={() => setHovered(node.id)}
                  onPointerLeave={() => setHovered(null)}
                >
                  <circle
                    r={node.id === active ? radius + 2.5 : radius}
                    fill={node.color || DEFAULT_COLOR}
                    fillOpacity={node.id === active ? 0.95 : 0.8}
                    stroke="rgb(var(--surface))"
                    strokeWidth={1.5}
                    vectorEffect="non-scaling-stroke"
                  />
                  {showLabel && (
                    <text
                      y={-(radius + 6)}
                      fontSize={10}
                      textAnchor="middle"
                      fill="rgb(var(--fg))"
                      stroke="rgb(var(--surface))"
                      strokeWidth={3}
                      strokeLinejoin="round"
                      style={{ pointerEvents: 'none', paintOrder: 'stroke' }}
                    >
                      {node.label.length > 22 ? `${node.label.slice(0, 21)}…` : node.label}
                    </text>
                  )}
                </g>
              );
            })}
          </g>
        </svg>

        <div className="pointer-events-none absolute bottom-2 left-3 text-[11px] text-fg-subtle">
          {visible.nodes.length} nodes · {visible.edges.length} relations
          {visible.truncated ? ` · top ${visible.nodes.length} of ${visible.total}` : ''}
        </div>
      </div>

      <div className="border-t border-line px-4 py-3 text-xs">
        {selectedNode ? (
          <div className="space-y-1">
            <p className="flex flex-wrap items-center gap-2">
              <span
                aria-hidden
                className="h-2.5 w-2.5 rounded-full"
                style={{ backgroundColor: selectedNode.color || DEFAULT_COLOR }}
              />
              <span className="text-sm font-medium text-fg">{selectedNode.label}</span>
              <span className="text-fg-subtle">{typeName(selectedNode.type)}</span>
            </p>
            <p className="truncate font-mono text-[11px] text-fg-subtle">{selectedNode.id}</p>
            <p className="text-fg-muted">
              {selectedNode.degree} direct relation{selectedNode.degree === 1 ? '' : 's'}
            </p>
            {selectedNode.smiles && (
              <p className="break-all font-mono text-[11px] text-fg-subtle">
                SMILES {selectedNode.smiles}
              </p>
            )}
            {selectedNode.formula && (
              <p className="font-mono text-[11px] text-fg-subtle">{selectedNode.formula}</p>
            )}
          </div>
        ) : (
          <p className="text-fg-subtle">
            Hover to trace a node’s neighbours. Drag to move, scroll to zoom.
          </p>
        )}
      </div>
    </div>
  );
}

/** Centre the current nodes in the viewport. */
function fit(
  viewRef: React.MutableRefObject<{ x: number; y: number; k: number }>,
  nodes: SimNode[],
  setView: (value: { x: number; y: number; k: number }) => void
) {
  if (!nodes.length) return;
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const node of nodes) {
    minX = Math.min(minX, node.x);
    minY = Math.min(minY, node.y);
    maxX = Math.max(maxX, node.x);
    maxY = Math.max(maxY, node.y);
  }
  const width = Math.max(maxX - minX, 120) + 90;
  const height = Math.max(maxY - minY, 120) + 90;
  const k = Math.min(1.4, Math.min(WIDTH / width, HEIGHT / height));
  const cx = (minX + maxX) / 2;
  const cy = (minY + maxY) / 2;
  viewRef.current = { k, x: WIDTH / 2 - cx * k, y: HEIGHT / 2 - cy * k };
  setView(viewRef.current);
}
