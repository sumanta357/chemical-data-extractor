/**
 * Graph data for the interactive network panel.
 *
 * The engine already exposes `/api/search/{id}/graph`, but on a local run the
 * Next.js server has no route to it. `buildGraph` reads the same export CSVs
 * and returns exactly the same shape, so the panel has one contract whether the
 * search ran locally or on the hosted Python engine.
 */

export interface GraphNodeData {
  id: string;
  label: string;
  type: string;
  color: string;
  smiles?: string;
  formula?: string;
}

export interface GraphEdgeData {
  source: string;
  target: string;
  label: string;
  relation: string;
}

export interface SearchGraph {
  nodes: { data: GraphNodeData }[];
  edges: { data: GraphEdgeData }[];
  node_count: number;
  edge_count: number;
}

/** One colour per entity family, warm-neutral friendly and distinct in both themes. */
export const TYPE_COLORS: Record<string, string> = {
  COMPOUND: '#4f46e5',
  LIGAND: '#4f46e5',
  DRUG: '#4f46e5',
  PROTEIN: '#dc2626',
  TARGET: '#dc2626',
  ENZYME: '#dc2626',
  GENE: '#7c3aed',
  PATHWAY: '#d97706',
  STRUCTURE: '#059669',
  PDB: '#059669',
  PATENT: '#b45309',
  PUBLICATION: '#0891b2',
  DISEASE: '#db2777',
};
export const DEFAULT_COLOR = '#78716c';

/** "Entity;Compound" -> "COMPOUND". */
export function primaryLabel(label: string, uid: string): string {
  for (const part of String(label).split(';')) {
    const clean = part.trim().toUpperCase();
    if (clean && clean !== 'ENTITY') return clean;
  }
  const prefix = uid.split(':')[0];
  return (prefix || 'OTHER').toUpperCase();
}

export function typeColor(type: string): string {
  return TYPE_COLORS[type] ?? DEFAULT_COLOR;
}

/**
 * Minimal RFC-4180 CSV parser: quoted fields, escaped quotes, and newlines
 * inside a quoted abstract must not split a row.
 */
export function parseCsv(text: string): Record<string, string>[] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = '';
  let quoted = false;

  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          field += '"';
          i += 1;
        } else {
          quoted = false;
        }
      } else {
        field += ch;
      }
    } else if (ch === '"') {
      quoted = true;
    } else if (ch === ',') {
      row.push(field);
      field = '';
    } else if (ch === '\n') {
      row.push(field);
      rows.push(row);
      row = [];
      field = '';
    } else if (ch !== '\r') {
      field += ch;
    }
  }
  if (field.length > 0 || row.length > 0) {
    row.push(field);
    rows.push(row);
  }

  const [header, ...body] = rows;
  if (!header) return [];
  // Excel and Neo4j both like to add a byte-order mark: drop it, or every
  // `uid:ID` lookup fails on the first column.
  const names = header.map((name) => name.replace(/^\ufeff/, '').trim());
  return body
    .filter((cells) => cells.some((cell) => cell.trim().length > 0))
    .map((cells) => {
      const out: Record<string, string> = {};
      names.forEach((name, idx) => {
        out[name] = cells[idx] ?? '';
      });
      return out;
    });
}

export function buildGraph(nodesCsv: string, edgesCsv: string): SearchGraph {
  const nodes: SearchGraph['nodes'] = [];
  const known = new Set<string>();

  for (const row of parseCsv(nodesCsv)) {
    const uid = (row['uid:ID'] || '').trim();
    if (!uid) continue;
    const type = primaryLabel(row[':LABEL'] || '', uid);
    nodes.push({
      data: {
        id: uid,
        label: (row['name'] || uid).slice(0, 60),
        type,
        color: typeColor(type),
        smiles: row['smiles'] || '',
        formula: row['formula'] || '',
      },
    });
    known.add(uid);
  }

  const edges: SearchGraph['edges'] = [];
  for (const row of parseCsv(edgesCsv)) {
    const source = (row[':START_ID'] || '').trim();
    const target = (row[':END_ID'] || '').trim();
    if (!source || !target || !known.has(source) || !known.has(target)) continue;
    const relation = row[':TYPE'] || 'related_to';
    const activity = row['activity_type'] || '';
    const value = row['activity_value'] || '';
    edges.push({
      data: {
        source,
        target,
        relation,
        label: value ? `${activity}=${value}` : relation,
      },
    });
  }

  return {
    nodes,
    edges,
    node_count: nodes.length,
    edge_count: edges.length,
  };
}
