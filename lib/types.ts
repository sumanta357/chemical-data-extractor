export interface SearchRequest {
  query: string;
  query_type: 'protein' | 'ligand' | 'auto';
  hops: number;
}

export interface ExportFile {
  name: string;
  size_bytes: number;
  size_display: string;
  url: string;
}

export interface SearchArchive {
  provider: 'gcs';
  bucket: string;
  object: string;
  filename: string;
  size_bytes: number;
  size_display: string;
  uploaded_at: string;
}

export interface SearchState {
  search_id: string;
  query: string;
  query_type: string;
  hops: number;
  status: 'queued' | 'running' | 'completed' | 'failed';
  progress: string | null;
  /** Which of the engine's own pipeline steps is running (1..step_total). */
  step?: number | null;
  step_total?: number | null;
  /** The engine's title for the current step, as it printed it. */
  step_label?: string | null;
  log: string[];
  export_files: ExportFile[];
  /** Durable archive in Google Cloud Storage, when the engine made one. */
  storage?: SearchArchive | null;
  export_dir: string;
  /** base64 file payloads returned by the hosted Python engine (production) */
  base64_files?: Record<string, string>;
  /** Hosted Python engine (Render) binding — set when SEARCH_ENGINE_URL is used */
  remote_engine_url?: string;
  /** Search id on the hosted Python engine */
  remote_search_id?: string;
  /**
   * Who created this search, as the browser that ran it identifies itself.
   * `null` for a search created before ownership was recorded; those stay
   * readable, matching the engine's guest-tier behaviour.
   */
  owner_key?: string | null;
  /** Consecutive failed refreshes against the hosted engine */
  remote_failures?: number;
  /** Epoch ms of the last observed change in remote status/progress/log size */
  remote_last_change_ms?: number;
  /** Fingerprint of the last remote snapshot, for stall detection */
  remote_last_fingerprint?: string;
  created_at: string;
  elapsed_seconds: number | null;
  error: string | null;
}

export interface SearchSummary {
  archived?: boolean;
  project?: string;
  search_id: string;
  query: string;
  hops?: number | null;
  status: string;
  progress: string | null;
  created_at: string;
  elapsed_seconds: number | null;
  file_count: number;
}

export interface LogResponse {
  search_id: string;
  status: string;
  offset: number;
  total_lines: number;
  new_lines: string[];
}

/** One entity in the interactive network view, straight from nodes.csv. */
export interface GraphNodeData {
  id: string;
  label: string;
  name: string;
  type: string;
  color: string;
  canonical_id: string;
  cross_references: string;
  smiles: string;
  formula: string;
  molecular_weight: string;
  bioactivity_summary: string;
}

export interface GraphEdgeData {
  source: string;
  target: string;
  label: string;
  relation: string;
  pchembl: string | null;
  record?: number;
  family?: string;
}

export interface GraphNode {
  data: GraphNodeData;
}

export interface GraphEdge {
  data: GraphEdgeData;
}

/**
 * The real graph behind a finished search, read from its own nodes.csv and
 * edges.csv. Capped for the canvas: `truncated` says so, and the totals let
 * the UI state honestly how much of the network is on screen.
 */
export interface SearchGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  node_count: number;
  edge_count: number;
  node_total: number;
  edge_total: number;
  truncated: boolean;
}

/** Binding (Ki, Kd) or functional (IC50, EC50) measurement summary. */
export interface FamilyStat {
  n: number;
  median: number | null;
  low: number | null;
  high: number | null;
}

/** One target the result graph contains, for the filter picker. */
export interface TargetOption {
  organism?: string;
  uid: string;
  name: string;
  compound_count: number;
  affinity_count: number;
}

/** Measurements for one compound at one target, with its evidence. */
export interface TargetGrade {
  uid: string;
  name: string;
  grade: null;
  label: null;
  median: number | null;
  datapoints: number;
  evidence_count: number;
  missing_assay_ids: number;
  low: number | null;
  high: number | null;
  compound_count?: number;
  families: { binding: FamilyStat; functional: FamilyStat; 'cell-based'?: FamilyStat; other?: FamilyStat };
}

/** Physical properties from PubChem, saved by enrichment. */
export interface PhyschemProps {
  xlogp?: string;
  tpsa?: string;
  hbd?: string;
  hba?: string;
  rotatable_bonds?: string;
  lipinski_violations?: string;
}

/** What the active target / pChEMBL filter kept and left out. */
export interface ScopeInfo {
  target: string | null;
  target_name: string | null;
  min_pchembl: number | null;
  compounds_total: number;
  compounds_shown: number;
  nodes_total: number;
  nodes_shown: number;
  edges_total: number;
  edges_shown: number;
  patent_uids: string[];
}

/** Decision intelligence computed by the engine from the finished graph. */
export interface DecisionIntel {
  search_id: string;
  query: string;
  node_count: number;
  edge_count: number;
  targets: TargetOption[];
  filter: { target: string | null; min_pchembl: number | null };
  scope: ScopeInfo;
  query_resolution: Array<{
    uid: string;
    name: string;
    type: string;
    canonical_id: string;
  }>;
  provenance: {
    node_types: Array<{ type: string; count: number }>;
    edge_types: Array<{ type: string; count: number }>;
    sources: Array<{ source: string; count: number }>;
    note: string;
  };
  feasibility: {
    grade: null;
    label: string | null;
    scored_compounds: number;
    bounds_only: number;
    missing_assay_ids: number;
    affinity_datapoints: number;
    evidence_count?: number;
    median_pchembl?: number | null;
    low?: number | null;
    high?: number | null;
    families?: { binding: FamilyStat; functional: FamilyStat; 'cell-based'?: FamilyStat; other?: FamilyStat };
    targets?: TargetGrade[];
    method: string;
    compounds: Array<{
      uid: string;
      name: string;
      grade: null;
      label: null;
      potency_score: number | null;
      datapoints: number;
      evidence_count?: number;
      best_value: number | null;
      low?: number | null;
      high?: number | null;
      target_count?: number;
      selectivity_gap?: number | null;
      targets?: TargetGrade[];
      families?: { binding: FamilyStat; functional: FamilyStat; 'cell-based'?: FamilyStat; other?: FamilyStat };
      smiles?: string;
      formula?: string;
      molecular_weight?: string;
      physchem?: PhyschemProps | null;
      pubchem_cid?: string;
      pubchem_image?: string;
      chembl_url?: string;
    }>;
    note: string;
  };
  ip: {
    /**
     * `insufficient_data` is the honest answer when no patent document was
     * retrieved: it is not a green light, and it must not be rendered as one.
     */
    status: 'documents_found' | 'insufficient_data';
    reason: string;
    patents: Array<{ uid: string; name: string; year: number | null }>;
    caveat: string;
    /** What was (and was not) searched for this signal. */
    scope?: string;
    /** The date the signal was computed, ISO YYYY-MM-DD. */
    assessed_at?: string;
  };
  dark_literature: {
    patent_count: number;
    compounds_with_patents: number;
    overlap_signals: number;
    compounds: Array<{ uid: string; name: string; patent_count: number }>;
    reading: string;
    caveat: string;
  };
  moa: {
    query: string;
    structure_count: number;
    activity_count: number;
    targets: Array<{ uid?: string; name: string; example: MoaEvidence; count: number }>;
    structures: Array<{ pdb_id: string; compound: string }>;
    potency_edges: MoaEvidence[];
    compounds: Array<{ uid: string; name: string; smiles: string }>;
    publications: number;
    patents: number;
  };
  vendors: {
    compounds: Array<{
      uid: string;
      name: string;
      smiles: string;
      identifier: string;
      identifier_kind: string;
      vendors_url: string;
    }>;
    registry: string;
    note: string;
  };
  toxicity: {
    statement_count: number;
    compound_count: number;
    compounds: Array<{
      uid: string;
      name: string;
      statements: Array<{
        uid: string;
        section: string;
        statement: string;
        citation: string;
      }>;
    }>;
    reading: string;
    caveat: string;
  };
  not_assessed: string[];
}

/** One patent row, exactly as the export recorded it. */
export interface PatentRecord {
  uid: string;
  number: string;
  title: string;
  year: number | null;
  assignee: string;
  compound: string;
  url: string;
}

/** The patent register for a finished search. */
export interface SearchPatents {
  search_id?: string;
  patent_count: number;
  compound_count: number;
  compounds: string[];
  patents: PatentRecord[];
  truncated: boolean;
}

interface MoaEvidence {
  compound: string;
  compound_uid?: string;
  target: string;
  target_uid?: string;
  organism?:string;
  source?:string;
  record_id?:string;
  qualifier?:string;
  activity_type: string;
  family?: 'binding' | 'functional' | 'cell-based' | 'other';
  assay_id?: string;
  value: string;
  units: string;
  pchembl: number;
}
