import { spawn } from 'child_process';
import path from 'path';
import fs from 'fs';
import { buildExportLink, type ExportLink } from './export-token';
import { isPatentDocument, patentLink } from './patents';
import type {
  SearchState,
  ExportFile,
  SearchGraph,
  GraphNode,
  GraphEdge,
  PatentRecord,
  SearchPatents,
  DecisionIntel,
} from './types';

// python-api lives next to the Next app; decision.py owns the verdict maths.
const PY_API_DIR = path.join(process.cwd(), 'python-api');

// ── In-memory search state ──────────────────────────────────────────────
//
// Next bundles every route handler separately, so a module-level Map is
// duplicated per route: the POST /api/search handler kept the only copy of a
// running search, and GET /api/search/{id} — a different bundle — answered 404
// for the search it had just created. The UI therefore reported "Search lost —
// engine restarted" for a run that completed and wrote all its exports, and
// History listed nothing. Process-wide state in route handlers belongs on
// globalThis, which every bundle in the process shares and a dev recompile does
// not reset.
type SearchStore = Map<string, SearchState>;
const globalForSearches = globalThis as unknown as {
  __scigraphSearches?: SearchStore;
};
const searches: SearchStore =
  globalForSearches.__scigraphSearches ?? new Map<string, SearchState>();
globalForSearches.__scigraphSearches = searches;

// ── Persistence ─────────────────────────────────────────────────────────
const PERSIST_FILE = path.join(process.cwd(), '.scigraph_searches.json');
const MAX_SEARCH_AGE_MS = 24 * 60 * 60 * 1000; // 24 hours
const CLEANUP_INTERVAL_MS = 5 * 60 * 1000; // Run cleanup every 5 minutes

// Load persisted searches on module init
loadPersistedSearches();

// Start periodic cleanup
let _cleanupTimer: ReturnType<typeof setInterval> | null = null;
function startCleanupTimer() {
  if (_cleanupTimer) return;
  _cleanupTimer = setInterval(() => {
    runCleanup();
  }, CLEANUP_INTERVAL_MS);
  // Allow the process to exit even if the timer is running
  if (_cleanupTimer && typeof _cleanupTimer === 'object' && 'unref' in _cleanupTimer) {
    (_cleanupTimer as any).unref();
  }
}
startCleanupTimer();

function loadPersistedSearches(): void {
  try {
    if (!fs.existsSync(PERSIST_FILE)) return;
    const raw = fs.readFileSync(PERSIST_FILE, 'utf-8');
    const data: SearchState[] = JSON.parse(raw);
    for (const s of data) {
      // Only restore completed/failed searches (active ones are gone)
      if (s.status === 'completed' || s.status === 'failed') {
        searches.set(s.search_id, s);
      }
    }
  } catch {
    // Corrupt file or read error — start fresh
  }
}

/** Re-read one finished search from disk.
 *
 * A route bundle compiled or first hit before the search started has no entry
 * for it in memory, and after a server restart nothing does. The persisted
 * file is the same record History is built from, so reads fall back to it
 * instead of pretending the search never existed. */
function loadPersistedSearch(searchId: string): SearchState | undefined {
  try {
    if (!fs.existsSync(PERSIST_FILE)) return undefined;
    const data: SearchState[] = JSON.parse(fs.readFileSync(PERSIST_FILE, 'utf-8'));
    const found = data.find((s) => s.search_id === searchId);
    if (!found) return undefined;
    if (found.status !== 'completed' && found.status !== 'failed') return undefined;
    searches.set(found.search_id, found);
    return found;
  } catch {
    return undefined;
  }
}

/** The search, from memory when this bundle has it and from disk otherwise. */
function findSearch(searchId: string): SearchState | undefined {
  return searches.get(searchId) ?? loadPersistedSearch(searchId);
}

function persistSearches(): void {
  try {
    const data = Array.from(searches.values()).filter(
      (s) => s.status === 'completed' || s.status === 'failed'
    );
    // Keep only the most recent 50
    const sorted = data
      .sort(
        (a, b) =>
          new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
      )
      .slice(0, 50);
    fs.writeFileSync(PERSIST_FILE, JSON.stringify(sorted, null, 2), 'utf-8');
  } catch {
    // Read-only FS or write error — non-critical
  }
}

function runCleanup(): void {
  const now = Date.now();
  let changed = false;
  for (const [id, state] of Array.from(searches.entries())) {
    const age = now - new Date(state.created_at).getTime();
    if (age > MAX_SEARCH_AGE_MS && state.status !== 'running' && state.status !== 'queued') {
      // Clean up the export directory if it exists
      try {
        if (state.export_dir && fs.existsSync(state.export_dir)) {
          fs.rmSync(state.export_dir, { recursive: true, force: true });
        }
      } catch {
        // non-critical
      }
      searches.delete(id);
      changed = true;
    }
  }
  if (changed) persistSearches();
}

// ── Constants ───────────────────────────────────────────────────────────
const BASE_DIR = process.cwd();
const EXPORTS_DIR = path.join(BASE_DIR, 'exports');

// Production (Vercel) has a read-only filesystem — never crash module load
// if we can't create the exports dir here.
try {
  if (!fs.existsSync(EXPORTS_DIR)) {
    fs.mkdirSync(EXPORTS_DIR, { recursive: true });
  }
} catch {
  // read-only FS (production hosting) — exports are served via the hosted
  // engine or kept in memory.
}

// ── Helpers ─────────────────────────────────────────────────────────────

function formatSize(size: number): string {
  for (const unit of ['B', 'KB', 'MB']) {
    if (size < 1024) return `${size.toFixed(0)} ${unit}`;
    size /= 1024;
  }
  return `${size.toFixed(1)} GB`;
}

function listExportFiles(exportDir: string): ExportFile[] {
  const files: ExportFile[] = [];
  const dirPath = path.resolve(exportDir);
  if (!fs.existsSync(dirPath)) return files;

  try {
    const entries = fs.readdirSync(dirPath, { withFileTypes: true });
    for (const entry of entries.sort((a, b) => a.name.localeCompare(b.name))) {
      if (entry.isFile() && !entry.name.startsWith('.')) {
        const stat = fs.statSync(path.join(dirPath, entry.name));
        files.push({
          name: entry.name,
          size_bytes: stat.size,
          size_display: formatSize(stat.size),
          url: `/api/exports/${entry.name}?search_id=${exportDir.split('/').pop()?.split('_')[0] || ''}`,
        });
      }
    }
  } catch {
    // directory might not be readable
  }
  return files;
}

function guessMime(filename: string): string {
  const ext = path.extname(filename).toLowerCase();
  const mimes: Record<string, string> = {
    '.csv': 'text/csv',
    '.json': 'application/json',
    '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    '.graphml': 'application/xml',
    '.cyjs': 'application/json',
    '.ttl': 'text/turtle',
    '.cypher': 'text/plain',
    '.parquet': 'application/octet-stream',
    '.png': 'image/png',
    '.txt': 'text/plain',
    '.md': 'text/markdown',
  };
  return mimes[ext] || 'application/octet-stream';
}

// ── Hosted engine helpers (production) ───────────────────────────────────

export function hostedEngineUrl(): string | null {
  const url = process.env.SEARCH_ENGINE_URL;
  return url ? url.replace(/\/+$/, '') : null;
}

export async function fetchJson(url: string, init?: RequestInit): Promise<any> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const text = await res.text().catch(() => '');
    throw new Error(`Engine HTTP ${res.status}: ${text.slice(0, 300)}`);
  }
  return res.json();
}

/**
 * Refresh a search's state from the hosted Python engine. Mutates the
 * SearchState in place so the Next.js routes can serve the UI unchanged.
 */
async function refreshRemoteState(
  state: SearchState,
  authorization?: string | null
): Promise<void> {
  if (!state.remote_engine_url || !state.remote_search_id) return;

  try {
    const data = await fetchJson(
      `${state.remote_engine_url}/api/search/${state.remote_search_id}`,
      {
        headers: authorization ? { authorization } : undefined,
        signal: AbortSignal.timeout(60_000),
      }
    );

    state.remote_failures = 0;
    // A finished search never goes back to "running". Two overlapping
    // refreshes can answer out of order, and the older one still says
    // "running"; applying it would leave a finished search stuck forever.
    const localFinished =
      state.status === 'completed' || state.status === 'failed';
    const remoteFinished =
      data.status === 'completed' || data.status === 'failed';
    if (localFinished && !remoteFinished) return;
    state.status = data.status || state.status;
    state.progress = data.progress ?? state.progress;
    // The engine reports the pipeline step it is inside; carried through so the
    // UI can show real stages instead of a spinner with a guess attached.
    if (typeof data.step === 'number') state.step = data.step;
    if (typeof data.step_total === 'number') state.step_total = data.step_total;
    if (typeof data.step_label === 'string') state.step_label = data.step_label;

    // Stall watchdog: if the engine keeps answering 200 but nothing changes
    // (status, progress, log size, elapsed) for 5 minutes on an active job,
    // the engine subprocess is orphaned — fail honestly instead of showing
    // "Queued..." forever.
    if (state.status === 'running' || state.status === 'queued') {
      const fingerprint = JSON.stringify([
        state.status,
        state.progress,
        Array.isArray(state.log) ? state.log.length : 0,
        state.elapsed_seconds,
      ]);
      const now = Date.now();
      if (fingerprint !== state.remote_last_fingerprint) {
        state.remote_last_fingerprint = fingerprint;
        state.remote_last_change_ms = now;
      } else if (
        state.remote_last_change_ms &&
        now - state.remote_last_change_ms > 5 * 60 * 1000
      ) {
        state.status = 'failed';
        state.error =
          'The search stalled with no activity for over 5 minutes (the free-tier engine can run out of memory on larger queries). Please run the search again.';
        state.log.push('Search stalled — no activity from the engine for 5 minutes.');
        state.elapsed_seconds = (now - Date.parse(state.created_at)) / 1000;
        persistSearches();
        return;
      }
    }

    if (Array.isArray(data.log)) state.log = data.log;
    if (typeof data.elapsed_seconds === 'number') {
      state.elapsed_seconds = data.elapsed_seconds;
    }
    if (data.error) state.error = data.error;

    if (Array.isArray(data.export_files)) {
      state.export_files = data.export_files.map((f: any) => ({
        name: f.name,
        size_bytes: f.size_bytes ?? 0,
        size_display: f.size_display ?? formatSize(f.size_bytes ?? 0),
        // Always route downloads through this app so the UI keeps working
        url: `/api/exports/${encodeURIComponent(f.name)}?search_id=${state.search_id}`,
      }));
    }

    // The engine archives a finished search to cloud storage. Carried through
    // like any other field so a completed search keeps its durable link after
    // a page reload.
    if (data.storage && typeof data.storage === 'object' && data.storage.object) {
      state.storage = {
        provider: 'gcs',
        bucket: data.storage.bucket ?? '',
        object: data.storage.object,
        filename: data.storage.filename ?? '',
        size_bytes: data.storage.size_bytes ?? 0,
        size_display: data.storage.size_display ?? formatSize(data.storage.size_bytes ?? 0),
        uploaded_at: data.storage.uploaded_at ?? '',
      };
    }

    // Persist state changes
    if (state.status === 'completed' || state.status === 'failed') {
      persistSearches();
    }
  } catch (err: any) {
    // Distinguish "engine says this job is gone" from "engine unreachable".
    // fetchJson throws Error('Engine HTTP 404: ...') for a lost job.
    const msg = String(err?.message || '');
    // A failed caller token says nothing about the job. Never let a poll
    // with missing or expired credentials fail the owner's search.
    if (msg.includes('HTTP 401') || msg.includes('HTTP 403')) return;
    const lost = msg.includes('HTTP 404');

    if (lost) {
      // The engine no longer knows this search (restart / OOM / recycle).
      // Mark failed honestly instead of serving a stale running state forever.
      state.status = 'failed';
      state.error =
        'The search engine restarted while this search was running. Please run the search again.';
      state.log.push('The search engine restarted before this search finished. Run the search again.');
      state.elapsed_seconds = (Date.now() - Date.parse(state.created_at)) / 1000;
      persistSearches();
      return;
    }

    // Transient error: tolerate a few in a row, then fail honestly.
    state.remote_failures = (state.remote_failures ?? 0) + 1;
    if (state.remote_failures >= 8) {
      state.status = 'failed';
      state.error = 'Lost contact with the search engine while running. Check the engine status and try again.';
      state.log.push('Lost contact with the search engine while running.');
      state.elapsed_seconds = (Date.now() - Date.parse(state.created_at)) / 1000;
      persistSearches();
    }
    // otherwise: keep last known state; the next poll will retry.
  }
}

async function startHostedSearch(
  searchId: string,
  query: string,
  queryType: string,
  hops: number,
  engineUrl: string,
  startTime: number,
  authorization?: string | null
): Promise<void> {
  const state = searches.get(searchId)!;
  try {
    state.log.push(`[${new Date().toISOString()}] Contacting hosted engine...`);
    const data = await fetchJson(`${engineUrl}/api/search`, {
      method: 'POST',
      headers: {
        'content-type': 'application/json',
        ...(authorization ? { authorization } : {}),
      },
      body: JSON.stringify({ query, query_type: queryType, hops }),
      signal: AbortSignal.timeout(120_000),
    });

    state.remote_engine_url = engineUrl;
    state.remote_search_id = data.search_id;
    state.status = data.status || 'running';
    state.progress = data.progress || 'Hosted engine running...';
    state.log.push(`  Hosted search started: ${data.search_id}`);
    if (Array.isArray(data.log)) {
      for (const line of data.log) {
        if (line && line.trim()) {
          state.log.push(line);
          updateProgress(line, state);
        }
      }
    }

    // First refresh gets the current snapshot immediately.
    await refreshRemoteState(state);
    state.elapsed_seconds = (Date.now() - startTime) / 1000;
  } catch (err: any) {
    state.status = 'failed';
    state.error = err.message || 'Hosted engine unreachable';
    state.log.push(`❌ Hosted engine error: ${err.message}`);
    state.elapsed_seconds = (Date.now() - startTime) / 1000;
    persistSearches();
  }
}

// ── Search Runner ───────────────────────────────────────────────────────

function runSearch(
  searchId: string,
  query: string,
  queryType: string,
  hops: number,
  exportDir: string,
  authorization?: string | null
): void {
  const state = searches.get(searchId)!;
  const startTime = Date.now();

  // Production: use the hosted Python engine (Render) — python3 and a
  // writable FS don't exist in the Vercel Node runtime.
  const engineUrl = hostedEngineUrl();
  if (engineUrl) {
    state.status = 'running';
    state.log.push(`[${new Date().toISOString()}] Starting search via hosted engine...`);
    state.log.push(`  Query: ${query} (${queryType}, ${hops}-hop)`);
    void startHostedSearch(searchId, query, queryType, hops, engineUrl, startTime, authorization);
    return;
  }

  // Sandbox/preview: run python3 locally.
  try {
    fs.mkdirSync(path.resolve(exportDir), { recursive: true });
  } catch (err: any) {
    state.status = 'failed';
    state.error = `Cannot create export directory: ${err.message}`;
    state.elapsed_seconds = 0;
    persistSearches();
    return;
  }

  const pythonCmd = 'python3';
  const pythonArgs = [
    path.join(BASE_DIR, 'api', 'scigraph.py'),
    query,
    '--query-type',
    queryType,
    '--hops',
    String(hops),
    '--export-dir',
    exportDir,
  ];

  state.status = 'running';
  state.log.push(`[${new Date().toISOString()}] Starting scigraph search...`);
  state.log.push(`  Query: ${query} (${queryType}, ${hops}-hop)`);
  state.log.push(`  Export: ${exportDir}`);

  const proc = spawn(pythonCmd, pythonArgs, {
    cwd: BASE_DIR,
    env: { ...process.env, PYTHONUNBUFFERED: '1' },
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  const keepLine = createLogFilter();
  const handleOutput = (data: Buffer) => {
    const lines = data.toString('utf-8').split('\n');
    for (const raw of lines) {
      const line = raw.replace(/\r$/, '');
      if (line.trim()) {
        // Interpreter internals belong in the server console, not in the run
        // log a customer reads.
        if (!keepLine(line)) {
          console.error('[engine]', line);
          continue;
        }
        state.log.push(line);
        updateProgress(line, state);
      }
    }
  };

  proc.stdout?.on('data', handleOutput);
  proc.stderr?.on('data', handleOutput);

  proc.on('close', async (code) => {
    state.log.push(`\n═══════════════════════════════════════════════════`);
    state.log.push(`  scigraph finished with exit code ${code}`);

    if (code === 0) {
      state.progress = '🧪 Enriching compounds with PubChem & CrossRef...';
      state.log.push('');
      state.log.push('═'.repeat(60));
      state.log.push('  Starting Enrichment Pipeline (PubChem SMILES / CrossRef metadata)');
      state.log.push('═'.repeat(60));

      try {
        await runEnrichment(exportDir, state);
        state.log.push(`  ✦ Enrichment pipeline completed`);
      } catch (err: any) {
        state.log.push(`  ⚠️  Enrichment step error: ${err.message}`);
      }

      state.status = 'completed';
      state.elapsed_seconds = (Date.now() - startTime) / 1000;
      state.export_files = listExportFiles(exportDir);

      const enrichedExists = state.export_files.some(
        (f) => f.name === 'enriched_data.xlsx'
      );
      state.progress = `✅ Completed in ${state.elapsed_seconds.toFixed(1)}s${
        enrichedExists ? ' + enriched multi-sheet Excel' : ''
      }`;
    } else {
      state.status = 'failed';
      state.error = `Process exited with code ${code}`;
      state.elapsed_seconds = (Date.now() - startTime) / 1000;
    }

    // Persist after completion/failure
    persistSearches();
  });

  proc.on('error', (err: any) => {
    if (err && err.code === 'ENOENT') {
      state.status = 'failed';
      state.error =
        'python3 is not available in this runtime and SEARCH_ENGINE_URL is not configured. ' +
        'Set SEARCH_ENGINE_URL (the hosted Python engine) to run searches in production.';
      state.log.push(`❌ python3 not found — set SEARCH_ENGINE_URL to use the hosted engine`);
      state.elapsed_seconds = (Date.now() - startTime) / 1000;
      persistSearches();
      return;
    }
    state.status = 'failed';
    state.error = err.message;
    state.log.push(`❌ Spawn error: ${err.message}`);
    state.elapsed_seconds = (Date.now() - startTime) / 1000;
    persistSearches();
  });
}

/**
 * Interpreter internals (missing wheels, tracebacks) are an operator problem,
 * not something a customer can act on. They are written to the server console
 * and kept out of the run log; the search still reports the failure in words.
 */
function createLogFilter(): (line: string) => boolean {
  let inTraceback = false;
  return (line: string) => {
    if (line.includes('Traceback (most recent call last)')) {
      inTraceback = true;
      return false;
    }
    if (inTraceback) {
      // Frames and echoed source are indented; the first unindented line ends
      // the traceback and is the exception itself, judged below.
      if (/^\s/.test(line) || !line.trim()) return false;
      inTraceback = false;
    }
    if (
      line.includes('Missing critical dependencies') ||
      line.includes('Please run: pip install')
    ) {
      return false;
    }
    if (/^\s+File "/.test(line) || /^[A-Za-z_][\w.]*(Error|Exception):/.test(line.trim())) {
      return false;
    }
    return true;
  };
}

function updateProgress(line: string, state: SearchState): void {
  // `── Step 2/6: Entity Resolution & Deduplication` and the bare section
  // headers like `[3/6] ENTITIES & CONNECTIONS SUMMARY` are the engine's own
  // step markers, so the UI can name the stage actually running.
  const stepHeader =
    /──\s*Step\s+(\d+)\s*\/\s*(\d+):\s*(.+)$/.exec(line) ??
    /^\s*\[(\d+)\s*\/\s*(\d+)\]\s*(.+)$/.exec(line);
  if (stepHeader) {
    state.step = Number(stepHeader[1]);
    state.step_total = Number(stepHeader[2]);
    state.step_label = stepHeader[3].trim().replace(/:$/, '');
    state.progress = line.trim();
    return;
  }
  if (line.includes('╔══ Hop')) {
    state.progress = line.trim();
  } else if (line.includes('Pipeline finished') || line.includes('finished successfully')) {
    state.progress = '✅ scigraph complete!';
  } else if (line.includes('Error') || line.toLowerCase().includes('error')) {
    state.progress = `⚠️ ${line.trim().slice(0, 100)}`;
  }
}

function runEnrichment(
  exportDir: string,
  state: SearchState
): Promise<void> {
  return new Promise((resolve, reject) => {
    const proc = spawn(
      'python3',
      [
        path.join(BASE_DIR, 'api', 'enrich_exports.py'),
        '--export-dir',
        exportDir,
      ],
      {
        cwd: BASE_DIR,
        env: { ...process.env, PYTHONUNBUFFERED: '1' },
        stdio: ['ignore', 'pipe', 'pipe'],
      }
    );

    proc.stdout?.on('data', (data: Buffer) => {
      const lines = data.toString('utf-8').split('\n');
      for (const raw of lines) {
        const line = raw.replace(/\r$/, '');
        if (line.trim()) {
          state.log.push(line);
          if (line.includes('Enriching compounds')) {
            state.progress = '🧪 ' + line.trim().slice(0, 80);
          } else if (line.includes('Downloading 2D')) {
            state.progress = '🖼️ ' + line.trim().slice(0, 80);
          } else if (line.includes('Enriching publications')) {
            state.progress = '📄 ' + line.trim().slice(0, 80);
          } else if (line.includes('Writing Excel')) {
            state.progress = '📊 ' + line.trim().slice(0, 80);
          } else if (line.includes('Enriched Excel saved')) {
            state.progress = '✅ Enrichment complete!';
          }
        }
      }
    });

    const keepErr = createLogFilter();
    proc.stderr?.on('data', (data: Buffer) => {
      const lines = data.toString('utf-8').split('\n');
      for (const raw of lines) {
        const line = raw.replace(/\r$/, '');
        if (!line.trim()) continue;
        if (!keepErr(line)) {
          console.error('[enrich]', line);
          continue;
        }
        state.log.push(line);
      }
    });

    proc.on('close', (code) => {
      if (code === 0) resolve();
      else reject(new Error(`Enrichment exit code ${code}`));
    });

    proc.on('error', reject);
  });
}

// ── Public API ──────────────────────────────────────────────────────────

export function createSearch(
  query: string,
  queryType: string,
  hops: number,
  ownerKey?: string | null,
  authorization?: string | null
): SearchState {
  const searchId = generateId(8);
  const cleanQ = query
    .replace(/[^a-zA-Z0-9_\-.]/g, '_')
    .slice(0, 30);
  const exportDir = path.join(EXPORTS_DIR, `${searchId}_${cleanQ}`);

  const state: SearchState = {
    search_id: searchId,
    query,
    query_type: queryType,
    hops,
    status: 'queued',
    progress: '⏳ Queued...',
    log: [],
    export_files: [],
    export_dir: exportDir,
    created_at: new Date().toISOString(),
    elapsed_seconds: null,
    error: null,
    owner_key: ownerKey ?? null,
  };

  searches.set(searchId, state);

  // Kick off the search asynchronously (not awaited)
  runSearch(searchId, query, queryType, hops, exportDir, authorization);

  return state;
}

export async function getSearch(
  searchId: string,
  authorization?: string | null
): Promise<SearchState | undefined> {
  const state = findSearch(searchId);
  if (!state) return undefined;

  // Hosted engine: refresh from the Python host on every poll.
  if (state.remote_engine_url && state.remote_search_id) {
    await refreshRemoteState(state, authorization);
  }

  if (state && state.status === 'completed' && state.export_files.length === 0) {
    state.export_files = listExportFiles(state.export_dir);
  }
  return state;
}

export async function getSearchLog(
  searchId: string,
  authorization?: string | null
): Promise<{ state: SearchState | undefined }> {
  const state = await getSearch(searchId, authorization);
  return { state };
}

// ── Graph reader (interactive network view) ─────────────────────────────

/** Canvas budget: the CSV is relevance-ordered, so the first N are the useful
 *  ones. Everything else stays in the downloadable exports. */
const GRAPH_NODE_LIMIT = 450;
const GRAPH_EDGE_LIMIT = 1200;

/** Split one CSV line, honouring quoted fields that contain commas. */
function splitCsvLine(line: string): string[] {
  const out: string[] = [];
  let field = '';
  let quoted = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (quoted) {
      if (ch === '"') {
        if (line[i + 1] === '"') {
          field += '"';
          i++;
        } else {
          quoted = false;
        }
      } else {
        field += ch;
      }
    } else if (ch === '"') {
      quoted = true;
    } else if (ch === ',') {
      out.push(field);
      field = '';
    } else {
      field += ch;
    }
  }
  out.push(field);
  return out;
}

function readCsvRecords(file: string): Record<string, string>[] {
  if (!fs.existsSync(file)) return [];
  const rows: Record<string, string>[] = [];
  // Some Excel/Windows writers start the file with a byte-order mark. Left in
  // place it becomes part of the first header name, so `uid:ID` never matches.
  const text = fs
    .readFileSync(file, 'utf-8')
    .replace(/^\uFEFF/, '')
    .replace(/\r\n/g, '\n');
  const lines = text.split('\n').filter((l) => l.length > 0);
  if (lines.length < 2) return rows;
  const header = splitCsvLine(lines[0]);
  for (const line of lines.slice(1)) {
    const cells = splitCsvLine(line);
    const row: Record<string, string> = {};
    header.forEach((key, i) => {
      row[key] = cells[i] ?? '';
    });
    rows.push(row);
  }
  return rows;
}

const TYPE_COLOR: Record<string, string> = {
  COMPOUND: '#3b82f6',
  LIGAND: '#3b82f6',
  PROTEIN: '#ef4444',
  TARGET: '#ef4444',
  STRUCTURE: '#22c55e',
  PDB: '#22c55e',
  ENZYME: '#f97316',
  GENE: '#a855f7',
  PATHWAY: '#eab308',
  PATENT: '#f59e0b',
  PUBLICATION: '#06b6d4',
  DISEASE: '#ec4899',
  // Every type the engine can emit needs a colour here and in GRAPH_TYPE_COLORS
  // (python-api/app.py). A missing key draws the node as anonymous grey (#6b7280).
  TOXICITY: '#14b8a6',
  ONTOLOGYTERM: '#f43f5e',
  REACTION: '#0ea5e9',
  DRUG: '#8b5cf6',
  ORGANISM: '#84cc16',
};

/**
 * The graph behind a finished search, read from its own nodes.csv / edges.csv
 * (or proxied from the hosted engine when this app is only the UI).
 *
 * Returns null when the search has no graph yet — a running search has no CSV
 * to read, and that is not an error.
 */
export async function getSearchGraph(
  searchId: string,
  authorization?: string | null
): Promise<SearchGraph | null> {
  const state = findSearch(searchId);
  if (!state) return null;

  if (state.remote_engine_url && state.remote_search_id) {
    try {
      return await fetchJson(
        `${state.remote_engine_url}/api/search/${state.remote_search_id}/graph`,
        {
          headers: authorization ? { authorization } : undefined,
          signal: AbortSignal.timeout(30_000),
        }
      );
    } catch {
      return null;
    }
  }

  const dir = state.export_dir;
  if (!dir) return null;
  const nodeRows = readCsvRecords(path.join(dir, 'nodes.csv'));
  const edgeRows = readCsvRecords(path.join(dir, 'edges.csv'));
  if (nodeRows.length === 0 || edgeRows.length === 0) return null;

  const nodes: GraphNode[] = [];
  const kept = new Set<string>();
  for (const row of nodeRows) {
    const id = (row['uid:ID'] ?? '').trim();
    if (!id) continue;
    if (nodes.length >= GRAPH_NODE_LIMIT) break;
    kept.add(id);
    const rawLabel = (row[':LABEL'] ?? 'Other').trim();
    const kind = rawLabel.split(';').pop() || 'Other';
    const name = (row.name || id).trim();
    nodes.push({
      data: {
        id,
        label: name.slice(0, 48),
        name,
        type: kind,
        color:
          TYPE_COLOR[kind.toUpperCase().replace(/[\s_]/g, '')] ?? '#6b7280',
        canonical_id: (row.canonical_id ?? '').trim(),
        cross_references: (row.cross_references ?? '').trim(),
        smiles: (row.smiles ?? '').trim(),
        formula: (row.formula ?? '').trim(),
        molecular_weight: (row.molecular_weight ?? '').trim(),
        bioactivity_summary: (row.bioactivity_summary ?? '').trim().slice(0, 160),
      },
    });
  }

  const edges: GraphEdge[] = [];
  for (const row of edgeRows) {
    const source = (row[':START_ID'] ?? '').trim();
    const target = (row[':END_ID'] ?? '').trim();
    if (!source || !target) continue;
    if (!kept.has(source) || !kept.has(target)) continue;
    if (edges.length >= GRAPH_EDGE_LIMIT) continue;
    const relation = (row[':TYPE'] ?? 'interacts').trim();
    const value = (row.activity_value ?? '').trim();
    const units = (row.units ?? '').trim();
    const activity = (row.activity_type ?? '').trim();
    edges.push({
      data: {
        source,
        target,
        label: (value ? `${activity} ${value} ${units}`.trim() : relation).slice(0, 48),
        relation,
        pchembl: (row.pchembl_value ?? '').trim() || null,
      },
    });
  }

  return {
    nodes,
    edges,
    node_count: nodes.length,
    edge_count: edges.length,
    node_total: nodeRows.length,
    edge_total: edgeRows.length,
    truncated: nodes.length < nodeRows.length || edges.length < edgeRows.length,
  };
}

/**
 * The earliest plausible year in a patent's identifiers, or null.
 *
 * Mirrors `_patent_year` in python-api/decision.py, so the number shown here
 * matches the year the IP verdict used.
 */
function patentYear(...texts: string[]): number | null {
  const nowYear = new Date().getFullYear();
  let earliest: number | null = null;
  for (const text of texts) {
    for (const match of (text || '').matchAll(/(19|20)\d{2}/g)) {
      const year = Number(match[0]);
      if (year >= 1980 && year <= nowYear && (earliest === null || year < earliest)) {
        earliest = year;
      }
    }
  }
  return earliest;
}


/**
 * Patent rows recovered from a graph response.
 *
 * Used when the engine serving the search predates the patents endpoint. The
 * graph is already capped for display, so the list can be shorter than the
 * export — `truncated` says so.
 */
export function patentsFromGraph(graph: SearchGraph): SearchPatents {
  const patents: PatentRecord[] = [];
  const names = new Map<string, string>();
  for (const node of graph.nodes ?? []) {
    names.set(node.data.id, node.data.name);
    if ((node.data.type ?? '').toUpperCase() !== 'PATENT') continue;
    const number = (node.data.canonical_id || node.data.id.split(':').pop() || '').trim();
    if (!number || !isPatentDocument(node.data.id, number)) continue;
    patents.push({
      uid: node.data.id,
      number,
      title: node.data.name || number,
      year: patentYear(node.data.id, node.data.name, node.data.canonical_id),
      assignee: '',
      compound: '',
      url: patentLink(number).href,
    });
  }

  const patentUids = new Set(patents.map((p) => p.uid));
  const linked = new Set<string>();
  for (const edge of graph.edges ?? []) {
    if ((edge.data.relation ?? '').toUpperCase() !== 'PATENTED_IN') continue;
    if (patentUids.has(edge.data.target)) linked.add(edge.data.source);
  }

  patents.sort((a, b) => (b.year ?? 0) - (a.year ?? 0) || a.number.localeCompare(b.number));
  return {
    patent_count: patents.length,
    compound_count: linked.size,
    compounds: Array.from(linked)
      .sort()
      .map((uid) => names.get(uid) || uid)
      .slice(0, 8),
    patents: patents.slice(0, 12),
    truncated: patents.length > 12 || Boolean(graph.truncated),
  };
}

/**
 * The patents behind a search, read from its own nodes.csv and edges.csv.
 *
 * Mirrors `GET /api/search/{id}/patents` in python-api/app.py. The graph is
 * where patents used to be technically present and practically invisible; this
 * is the list a reader can actually scan.
 */
export async function getSearchPatents(
  searchId: string,
  limit?: number,
  authorization?: string | null
): Promise<SearchPatents | null> {
  const state = findSearch(searchId);
  if (!state) return null;

  if (state.remote_engine_url && state.remote_search_id) {
    const base = `${state.remote_engine_url}/api/search/${state.remote_search_id}`;
    const remoteInit = {
      headers: authorization ? { authorization } : undefined,
      signal: AbortSignal.timeout(30_000),
    };
    try {
      return await fetchJson(`${base}/patents`, remoteInit);
    } catch {
      // A hosted engine built before this endpoint existed answers with its
      // index page or a 404. The graph endpoint carries the same patent nodes,
      // so fall back to it rather than showing the customer nothing until the
      // engine is rebuilt.
      try {
        const graph = (await fetchJson(`${base}/graph`, remoteInit)) as SearchGraph;
        return patentsFromGraph(graph);
      } catch {
        return null;
      }
    }
  }

  const dir = state.export_dir;
  if (!dir) return null;
  const nodeRows = readCsvRecords(path.join(dir, 'nodes.csv'));
  const edgeRows = readCsvRecords(path.join(dir, 'edges.csv'));
  if (nodeRows.length === 0) return null;

  const patents: PatentRecord[] = [];
  for (const row of nodeRows) {
    const uid = (row['uid:ID'] ?? '').trim();
    const label = (row[':LABEL'] ?? '').split(';').pop()?.trim().toUpperCase() ?? '';
    if (!uid.startsWith('PATENT:') && label !== 'PATENT') continue;
    const name = (row.name ?? '').trim();
    const number = (row.patent_number || row.canonical_id || uid.split(':').pop() || '').trim();
    if (!number || !isPatentDocument(uid, number)) continue;
    patents.push({
      uid,
      number,
      title: (row.title ?? '').trim() || name,
      year: patentYear(uid, name, row.canonical_id ?? '', row.publication_year ?? ''),
      assignee: (row.assignee ?? '').trim(),
      compound: (row.queried_compound ?? '').trim(),
      // Canonical document link: the recorded value is hyphenated
      // (`US-2019-0021252-A1`), which is not a Google Patents document URL.
      url: patentLink(number, row.google_patents_url).href,
    });
  }

  const patentUids = new Set(patents.map((p) => p.uid));
  const names = new Map(nodeRows.map((r) => [(r['uid:ID'] ?? '').trim(), (r.name ?? '').trim()]));
  const linked = new Set<string>();
  for (const row of edgeRows) {
    if ((row[':TYPE'] ?? '').trim().toUpperCase() !== 'PATENTED_IN') continue;
    if (patentUids.has((row[':END_ID'] ?? '').trim())) {
      linked.add((row[':START_ID'] ?? '').trim());
    }
  }

  patents.sort((a, b) => (b.year ?? 0) - (a.year ?? 0) || a.number.localeCompare(b.number));
  // Every patent by default: a twelve-row cap made a 30-patent search read as
  // "12 of 30", which looks like data went missing. `limit` stays available
  // for callers that want a preview.
  const listed = typeof limit === 'number' ? patents.slice(0, limit) : patents;
  return {
    patent_count: patents.length,
    compound_count: linked.size,
    compounds: Array.from(linked)
      .sort()
      .map((uid) => names.get(uid) || uid)
      .slice(0, 8),
    patents: listed,
    truncated: listed.length < patents.length,
  };
}

/**
 * The verdict bundle for a finished search: efficacy grade, IP freedom,
 * prior-art overlap, MoA evidence, vendor links and the toxicity statements.
 *
 * The arithmetic lives in python-api/decision.py, so this either proxies to the
 * hosted engine or runs that module locally — it never reimplements it. The
 * Next app had no route for this at all, so the panel 404'd in production and
 * none of the IP, prior-art or toxicity information could be seen.
 */
export async function getDecisionIntel(
  searchId: string,
  filter?: { target?: string | null; minPchembl?: number | null },
  authorization?: string | null
): Promise<DecisionIntel | null> {
  const state = findSearch(searchId);
  if (!state) return null;

  const target = filter?.target || '';
  const minPchembl =
    filter?.minPchembl != null && Number.isFinite(filter.minPchembl)
      ? filter.minPchembl
      : null;
  const query = new URLSearchParams();
  if (target) query.set('target', target);
  if (minPchembl != null) query.set('min_pchembl', String(minPchembl));
  const queryString = query.toString();

  if (state.remote_engine_url && state.remote_search_id) {
    try {
      return (await fetchJson(
        `${state.remote_engine_url}/api/search/${state.remote_search_id}/decision-intel${
          queryString ? `?${queryString}` : ''
        }`,
        {
          headers: authorization ? { authorization } : undefined,
          signal: AbortSignal.timeout(30_000),
        }
      )) as DecisionIntel;
    } catch {
      return null;
    }
  }

  const dir = state.export_dir;
  if (!dir || !fs.existsSync(path.join(dir, 'nodes.csv'))) return null;

  const script = [
    'import json, sys, pathlib',
    'sys.path.insert(0, sys.argv[1])',
    'import decision',
    'bundle = decision.decision_intel(sys.argv[2], sys.argv[3], exports_root=sys.argv[4], target=sys.argv[5] or None, min_pchembl=(float(sys.argv[6]) if sys.argv[6] else None))',
    'print(json.dumps(bundle) if bundle else "null")',
  ].join('\n');

  try {
    const out = await new Promise<string>((resolve, reject) => {
      // Pass this app's own exports root: decision.py otherwise validates
      // against the FastAPI service's EXPORTS_DIR, which is a different
      // directory in the two-process layout, so every verdict 404'd.
      const child = spawn(
        'python3',
        [
          '-c',
          script,
          PY_API_DIR,
          dir,
          state.query,
          EXPORTS_DIR,
          target,
          minPchembl != null ? String(minPchembl) : '',
        ],
        { cwd: path.dirname(PY_API_DIR) }
      );
      let stdout = '';
      let stderr = '';
      child.stdout.on('data', (chunk) => {
        stdout += chunk.toString();
      });
      child.stderr.on('data', (chunk) => {
        stderr += chunk.toString();
      });
      child.on('error', reject);
      child.on('close', (code) => {
        if (code === 0) resolve(stdout);
        else reject(new Error(stderr.slice(0, 300) || `decision.py exited ${code}`));
      });
    });
    const parsed = JSON.parse(out);
    return parsed ? ({ search_id: searchId, ...parsed } as DecisionIntel) : null;
  } catch {
    return null;
  }
}

export function listSearches(
  limit: number = 20,
  keep?: (state: SearchState) => boolean
): SearchState[] {
  return Array.from(searches.values())
    .filter((s) => !keep || keep(s))
    .sort(
      (a, b) =>
        new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
    )
    .slice(0, limit);
}

/**
 * The ownership record for a search, or undefined when there is no such search.
 *
 * `ownerKey` is null for a search created before owners were recorded; those
 * stay readable, like the engine's guest-tier searches. `hosted` says whether a
 * Python engine owns the files, and therefore the account, too.
 */
export function getSearchOwnership(
  searchId: string
): { ownerKey: string | null; hosted: boolean } | undefined {
  const state = findSearch(searchId);
  if (!state) return undefined;
  return {
    ownerKey: state.owner_key ?? null,
    hosted: Boolean(state.remote_engine_url && state.remote_search_id),
  };
}

export function getExportFilePath(
  filename: string,
  searchId?: string
): string | null {
  // Scoped to one search: never fall through to another search's directory,
  // or an identically named file (nodes.csv, graph.graphml) would be served
  // from whichever run happened to be scanned first.
  if (!searchId) return null;
  const state = findSearch(searchId);
  if (!state?.export_dir) return null;
  const base = path.resolve(state.export_dir);
  const p = path.resolve(base, filename);
  if (!p.startsWith(base + path.sep)) return null;
  return fs.existsSync(p) ? p : null;
}

export function getBase64File(
  searchId: string | undefined,
  filename: string
): string | null {
  if (!searchId) return null;
  const state = findSearch(searchId);
  if (state?.base64_files) {
    const b64 = state.base64_files[filename];
    if (b64) return b64;
  }
  return null;
}

/**
 * If the search is running on the hosted engine, return the full remote URL
 * for a given export file so the Next.js route can proxy the download.
 */
export function getRemoteExportUrl(
  searchId: string | undefined,
  filename: string
): string | null {
  if (!searchId) return null;
  const state = findSearch(searchId);
  if (state?.remote_engine_url && state.remote_search_id) {
    return `${state.remote_engine_url}/api/exports/${encodeURIComponent(
      filename
    )}?search_id=${state.remote_search_id}`;
  }
  return null;
}

/**
 * A signed, expiring URL for one export file.
 *
 * Cytoscape imports a network from a URL but cannot send a session cookie, so
 * the owner mints a capability URL here: from the hosted engine when there is
 * one (the engine mints it against its own public origin), otherwise locally.
 */
export async function getSearchExportLink(
  searchId: string,
  filename: string,
  origin: string,
  authorization?: string | null
): Promise<ExportLink | null> {
  const state = findSearch(searchId);
  if (!state) return null;

  if (state.remote_engine_url && state.remote_search_id) {
    const engineOrigin = state.remote_engine_url.replace(/\/+$/, '');
    const query = new URLSearchParams({
      file: filename,
      // The link points at the engine, because that is the host that signs it
      // and the one that verifies it when Cytoscape fetches the file.
      base_url: engineOrigin,
    });
    try {
      return (await fetchJson(
        `${engineOrigin}/api/search/${state.remote_search_id}/export-link?${query.toString()}`,
        {
          headers: authorization ? { authorization } : undefined,
          signal: AbortSignal.timeout(30_000),
        }
      )) as ExportLink;
    } catch {
      return null;
    }
  }

  const dir = state.export_dir;
  if (!dir) return null;
  const base = path.resolve(dir);
  const resolved = path.resolve(base, filename);
  if (path.dirname(resolved) !== base || !fs.existsSync(resolved)) return null;
  return buildExportLink(origin, searchId, filename);
}

/**
 * A fresh, time-limited download link for a search's cloud archive.
 *
 * Only the hosted engine owns the archive, so this proxies the engine's
 * `/api/search/{id}/cloud-link` endpoint with the caller's token. A locally run
 * search never has an archive and gets null.
 */
export async function getSearchCloudLink(
  searchId: string,
  authorization?: string | null
): Promise<{ url: string; expires_in?: number; object?: string; size_display?: string | null } | null> {
  const state = findSearch(searchId);
  if (!state) return null;
  if (!state.remote_engine_url || !state.remote_search_id) return null;
  try {
    return await fetchJson(
      `${state.remote_engine_url}/api/search/${state.remote_search_id}/cloud-link`,
      {
        headers: authorization ? { authorization } : undefined,
        signal: AbortSignal.timeout(30_000),
      }
    );
  } catch {
    return null;
  }
}

export { guessMime, EXPORTS_DIR };

// ── Utility ─────────────────────────────────────────────────────────────

function generateId(length: number): string {
  const chars = 'abcdefghijklmnopqrstuvwxyz0123456789';
  let result = '';
  for (let i = 0; i < length; i++) {
    result += chars[Math.floor(Math.random() * chars.length)];
  }
  return result;
}
