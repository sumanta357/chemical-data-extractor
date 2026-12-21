#!/usr/bin/env python3
"""
SciGraph Knowledge Graph Platform - Hosted Python API (Render / any Python host)

FastAPI backend that runs the scigraph search engine (api/scigraph.py) followed
by the enrichment pipeline (api/enrich_exports.py) as background jobs, and
exposes the polling API that the Next.js app proxies to:

    POST /api/search                 -> start a search (returns immediately)
    GET  /api/search/{id}            -> status + log + export file list
    GET  /api/search/{id}/log        -> incremental log
    GET  /api/exports/{filename}     -> download an export file
    GET  /api/searches               -> recent searches
    GET  /api/health                 -> health check

Run: uvicorn app:app --host 0.0.0.0 --port $PORT
"""

import asyncio
import hashlib
import hmac
import logging
import os
import re
import secrets
import shutil
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import quote, urlparse

from fastapi import FastAPI, HTTPException, Query, BackgroundTasks, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import requests as _requests

# Engine files (scigraph.py, enrich_exports.py) live in ../api/
ENGINE_DIR = Path(__file__).resolve().parent.parent / "api"
sys.path.insert(0, str(ENGINE_DIR))

# ── App Setup ────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Scientific Knowledge Graph Platform",
    description="Multi-hop automated scientific discovery engine. Search proteins, compounds, and pathways across 19 databases.",
    version="3.2.2",
)

# Writable state dirs (Render /tmp is writable; repo dirs may be read-only)
EXPORTS_DIR = Path(os.environ.get("EXPORTS_DIR", "/tmp/scigraph_exports"))
WORKSPACE_DIR = Path(os.environ.get("WORKSPACE_DIR", "/tmp/scigraph_workspace"))
EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)

# Persistent runtime logger (stderr/stdout outside poll logs)
LOG = logging.getLogger("scigraph.runtime")

# ── Signed export links ─────────────────────────────────────────────────────
# Browser downloads carry a session cookie. Cytoscape's "Network from URL"
# does not — it fetches the URL with no cookie at all — so a graph cannot be
# opened directly in Cytoscape without a capability URL. A link is an HMAC over
# (search_id, filename, expiry) and is minted only for the search's owner.
EXPORT_LINK_TTL_SECONDS = int(os.environ.get("EXPORT_LINK_TTL_SECONDS", "604800"))

_EXPORT_SIGNING_SECRET = (os.environ.get("EXPORT_SIGNING_SECRET") or "").strip()
if not _EXPORT_SIGNING_SECRET:
    # Keep local development working without a configured secret, but say
    # plainly that links become invalid on restart.
    _EXPORT_SIGNING_SECRET = secrets.token_urlsafe(32)
    LOG.warning(
        "EXPORT_SIGNING_SECRET is not set: signed export links will stop working "
        "when this process restarts. Set it to keep links valid across restarts."
    )


def _export_link_signature(search_id: str, filename: str, expires_at: int) -> str:
    payload = f"{search_id}:{filename}:{expires_at}".encode("utf-8")
    return hmac.new(
        _EXPORT_SIGNING_SECRET.encode("utf-8"), payload, hashlib.sha256
    ).hexdigest()


def _export_link_is_valid(
    search_id: str, filename: str, expires_at: int, signature: str
) -> bool:
    if expires_at < int(time.time()):
        return False
    expected = _export_link_signature(search_id, filename, expires_at)
    return hmac.compare_digest(expected, signature or "")


def _public_origin(http_request: Optional[Request]) -> str:
    """The origin the *browser* sees, not the one uvicorn sees.

    Render (and every reverse proxy) terminates TLS and forwards the request to
    uvicorn over plain HTTP, so ``request.base_url`` reports ``http://`` for a
    site that is actually served over HTTPS. A signed export link minted from
    that origin points at ``http://…``, and Chrome then refuses the download
    with "can't be downloaded securely" (its mixed-content download block).

    ``PUBLIC_BASE_URL`` wins when it is set — the reliable answer for hosts that
    do not forward proxy headers — otherwise the forwarded scheme and host are
    used, and only then the request's own URL.
    """
    configured = (os.environ.get("PUBLIC_BASE_URL") or "").strip().rstrip("/")
    if configured:
        parsed = urlparse(configured)
        if (
            parsed.scheme in ("http", "https")
            and parsed.netloc
            and parsed.path in ("", "/")
        ):
            return configured

    if http_request is None:
        return ""

    def _first_header(name: str) -> str:
        raw = http_request.headers.get(name) or ""
        return raw.split(",")[0].strip()

    scheme = _first_header("x-forwarded-proto") or http_request.url.scheme or "http"
    if scheme not in ("http", "https"):
        scheme = http_request.url.scheme or "http"
    host = (
        _first_header("x-forwarded-host")
        or http_request.headers.get("host")
        or http_request.url.netloc
    ).strip()
    if not host:
        return ""
    return f"{scheme}://{host}".rstrip("/")
LOG.setLevel(logging.DEBUG)
if not LOG.handlers:
    h = logging.StreamHandler(sys.stderr)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    LOG.addHandler(h)

# ── Accounts & payments (optional layer) ─────────────────────────────────────
# The platform keeps working exactly as before when this layer is disabled:
#   * no RAZORPAY_* keys  -> payments endpoints report "not configured"
#   * REQUIRE_AUTH=0      -> the unmetered guest tier is reopened
# Accounts are enforced by default, so a search is always attributable to a
# signed-in account and can be metered against that account's plan.
try:
    import billing as _billing
    # Search ownership lives in the accounts store. app.py reads it directly
    # (after a restart the in-memory owner is gone), so the module that owns
    # the table must be imported here, not only inside billing.py.
    import billing_store
    from routes_billing import router as billing_router
except Exception as _billing_import_error:  # pragma: no cover - defensive
    _billing = None
    billing_store = None
    billing_router = None
    LOG.warning("Billing layer unavailable (%s) — continuing without accounts",
                _billing_import_error)


# ── Durable export storage (optional layer) ──────────────────────────────────
# Exports are written to local disk and swept 24 hours after a search finishes,
# so nothing a user ran is still there a day later. With GCS_BUCKET and
# GOOGLE_APPLICATION_CREDENTIALS_JSON set, every completed search is also
# archived to Google Cloud Storage and given a durable link. Unset, the search
# path is unchanged.
try:
    import gcs_storage as _gcs
except Exception as _gcs_import_error:  # pragma: no cover - defensive
    _gcs = None
    LOG.warning("Cloud storage layer unavailable (%s) — exports stay local",
                _gcs_import_error)

try:
    import decision as _decision
except Exception as _decision_import_error:  # pragma: no cover - defensive
    _decision = None
    LOG.warning("Decision intelligence layer unavailable (%s)",
                _decision_import_error)


try:
    from db import DatabaseUnavailable as _DatabaseUnavailable

    @app.exception_handler(_DatabaseUnavailable)
    async def _accounts_unavailable(request: Request, exc):
        """A database outage must degrade accounts, never the whole site."""
        LOG.warning("Accounts store unavailable: %s", type(exc).__name__)
        return JSONResponse(
            status_code=503,
            content={"detail": {
                "message": "Accounts are temporarily unavailable. Please try again in a moment.",
                "code": "accounts_unavailable",
            }},
        )
except Exception:  # pragma: no cover - db module missing
    pass


def _entitlement_for_request(http_request: Optional[Request]):
    """Return (user, entitlement). Raises 401/402 for auth/quota problems.
    Do not start unowned work when account verification is unavailable."""
    if http_request is None:
        return None, {}
    if _billing is None:
        raise HTTPException(503, "Accounts unavailable")
    try:
        return _billing.require_search_entitlement(http_request)
    except HTTPException:
        raise
    except Exception as exc:
        LOG.warning("Entitlement check failed (%s)", type(exc).__name__)
        raise HTTPException(503, "Accounts unavailable") from exc


def _analyst_gate(http_request: Optional[Request]):
    """Check allowance before any provider call."""
    if _billing is None:
        raise HTTPException(503, "Accounts unavailable")
    try:
        # Sign-in first, so a 401 is never confused with a metering failure.
        user = _billing.require_analyst_entitlement(http_request)
        if user is None:
            return
        # Check before recording: recording first refused the last allowed
        # message (remaining hit 0) and counted every refused call as used.
        ent = _billing.entitlement_for(user)
        if ent["analyst_limit"] == 0:
            raise HTTPException(402,detail={"message":"AI messages are not included in this plan.",
                                         "code":"analyst_quota_reached","upgrade_url":"/pricing/"})
        if _billing.REQUIRE_AUTH and ent["analyst_remaining"] <= 0:
            raise HTTPException(
                status_code=402,
                detail={
                    "message": (f"You have used all {ent['analyst_limit']} AI analyst "
                                f"messages on the {ent['plan_name']} plan."),
                    "code": "analyst_quota_reached",
                    "upgrade_url": "/pricing/",
                },
            )
        return user["id"], ent["analyst_limit"]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "Metering unavailable") from exc


def _record_search_usage(search_id: str) -> None:
    """Count one search once its job completed (best effort, never fatal)."""
    if _billing is not None:
        try:
            _billing.record_search_usage(search_id)
        except Exception as exc:
            LOG.warning("Search usage accounting failed (%s)", exc)


# ── Persistent search state (SQLite) ─────────────────────────────────────────
import sqlite3
import json as _json

SEARCH_DB = Path(os.environ.get("SEARCH_DB", "/tmp/scigraph_searches.db"))
# Verified status of the implemented data sources, regenerated by
# scripts/audit_data_sources.py. Kept as a file so serving the interface never
# has to probe 18 upstreams on a request.
DATA_SOURCES_FILE = Path(
    os.environ.get(
        "DATA_SOURCES_FILE",
        str(Path(__file__).resolve().parent / "data_sources_status.json"),
    )
)

# Why a search in the database stopped. Written at startup and at shutdown so
# the History list and the poller read the same explanation.
_INTERRUPTED_REASON = "server restarted while the search was running"


import research
import threading
from contextlib import closing

def _init_db():
    research.migrate(SEARCH_DB)
    with closing(sqlite3.connect(str(SEARCH_DB))) as conn, conn:
        # Enable WAL mode for concurrent read/write without blocking
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS searches (
                search_id TEXT PRIMARY KEY,
                query TEXT NOT NULL,
                query_type TEXT DEFAULT 'auto',
                hops INTEGER DEFAULT 1,
                status TEXT DEFAULT 'queued',
                progress TEXT DEFAULT '',
                log TEXT DEFAULT '[]',
                export_files TEXT DEFAULT '[]',
                export_dir TEXT DEFAULT '',
                created_at TEXT DEFAULT '',
                elapsed_seconds REAL,
                error TEXT,
                storage TEXT DEFAULT '{}'
            )
        """)
        # SQLite has no ADD COLUMN IF NOT EXISTS, so inspect first. Fresh
        # databases already have the column from the CREATE above.
        existing = {r[1] for r in conn.execute("PRAGMA table_info(searches)")}
        if "charge_search" not in existing:
            conn.execute("ALTER TABLE searches ADD COLUMN charge_search INTEGER")
        if "storage" not in existing:
            conn.execute("ALTER TABLE searches ADD COLUMN storage TEXT DEFAULT '{}'")
        # A process that was killed (OOM, redeploy, free-tier recycle) leaves
        # rows at queued or running that no worker will ever finish. Nothing
        # else reconciled them: the History list showed "Running" forever and
        # the page tried to resume a job that no longer existed. This runs at
        # import, before the loader below, so those rows load back as failed
        # with an explanation instead of being skipped.
        reconciled = conn.execute(
            "UPDATE searches SET status = 'failed', error = ?, progress = ? "
            "WHERE status IN ('queued', 'running')",
            (_INTERRUPTED_REASON, f"Interrupted: {_INTERRUPTED_REASON}"),
        ).rowcount
        if reconciled:
            LOG.info("Marked %d interrupted search(es) as failed", reconciled)
    # In-memory cache for active searches (fast access during polling)
searches: dict[str, dict] = {}

def _load_json_column(raw, default, text_as_list: bool = False):
    """Read a JSON text column, tolerating rows written before the format was
    stable. `_truncate_completed_logs` used to write plain text into `log`,
    which raised on json.loads and silently emptied the whole startup loader."""
    if raw is None or raw == "":
        return default
    try:
        return _json.loads(raw)
    except (TypeError, ValueError):
        return [str(raw)] if text_as_list else default


def _saved_run(row):
    sid = row["search_id"]
    return {
        "search_id": sid, "query": row["query"], "query_type": row["query_type"],
        "hops": row["hops"], "status": row["status"], "progress": row["progress"],
        "log": _load_json_column(row["log"], [], text_as_list=True),
        "export_files": _load_json_column(row["export_files"], []),
        "export_dir": row["export_dir"], "created_at": row["created_at"],
        "elapsed_seconds": row["elapsed_seconds"], "error": row["error"],
        "storage": _load_json_column(row["storage"], {}),
        "charge_search": row["charge_search"],
    }


def _lookup_run(sid):
    if sid in searches:
        return searches[sid]
    with research.transaction(SEARCH_DB) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM searches WHERE search_id=? AND status IN ('completed','failed')",(sid,)).fetchone()
    return _saved_run(row) if row else None


# Load any completed searches from DB on startup
def _restore_searches_from_db() -> None:
    """Fill the in-memory cache with finished searches from the database.

    Returns nothing; never raises. One malformed column used to abort the whole
    loop, so a database with one old row showed an empty History after restart.
    """
    try:
        with closing(sqlite3.connect(str(SEARCH_DB))) as conn, conn:
            conn.row_factory = sqlite3.Row
            for row in conn.execute("SELECT * FROM searches WHERE status IN ('completed','failed') ORDER BY created_at DESC LIMIT 50"):
                searches[row["search_id"]] = _saved_run(row)
    except Exception as exc:
        LOG.warning("Could not restore searches from the database: %s", exc)


_restore_searches_from_db()

_PARTIAL_BOOK = "Partial results. Workbook unavailable. Retry Excel above the results without a search charge."


def _save_search(state: dict, *, required=False):
    """Persist search state to SQLite."""
    try:
        with closing(sqlite3.connect(str(SEARCH_DB), timeout=10)) as conn, conn:
            conn.execute("""
                INSERT INTO searches (search_id, query, query_type, hops, status, progress,
                    log, export_files, export_dir, created_at, elapsed_seconds, error, storage, charge_search)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(search_id) DO UPDATE SET
                    status=excluded.status, progress=excluded.progress, log=excluded.log,
                    export_files=excluded.export_files, elapsed_seconds=excluded.elapsed_seconds,
                    error=excluded.error, storage=excluded.storage,
                    charge_search=COALESCE(searches.charge_search,excluded.charge_search)
            """, (
                state["search_id"], state["query"], state.get("query_type","auto"),
                state.get("hops",1), state["status"], state.get("progress",""),
                _json.dumps(state.get("log",[])), _json.dumps(state.get("export_files",[])),
                state.get("export_dir",""), state.get("created_at",""),
                state.get("elapsed_seconds"), state.get("error"),
                _json.dumps(state.get("storage", {})), state.get("charge_search"),
            ))
    except Exception as e:
        if required:
            raise HTTPException(503, "Cannot persist search") from e
        LOG.warning("Search persistence failed: %s", type(e).__name__)
    if billing_store and (state.get("status")=="failed" or state.get("error")==_PARTIAL_BOOK):
        try:
            billing_store.finalize_search(state["search_id"],False)
        except Exception:
            LOG.warning("Reservation release deferred to recovery")

_init_db()

# Flag to guard first-request cleanup (defined at module level so root() never gets NameError)
_cleanup_done: bool = False

# Shutdown event for the periodic cleanup coroutine
_shutdown = asyncio.Event()

# How many searches may run at once. Each search spawns a Python subprocess
# that fans out to 100+ database connectors, so this is the memory knob on a
# small container: the Render free tier is 512MB shared with Node, and a third
# concurrent engine is what tips it into an OOM kill. Two keeps searches
# genuinely parallel — a second user no longer waits behind a 20-minute first
# search — while staying inside what 512MB survives. Raise it on a bigger plan
# (Starter, 1GB+) with MAX_CONCURRENT_SEARCHES; 1 restores the old queue.
MAX_CONCURRENT_SEARCHES = max(1, int(os.environ.get("MAX_CONCURRENT_SEARCHES", "2")))

# Colours for the network view, keyed by entity type in upper case. Kept
# identical to TYPE_COLOR in lib/search-engine.ts: both paths serve the same
# graph, and a type missing here reached the canvas as an anonymous grey dot.
# The grey fallback is only for a type this map has never seen.
GRAPH_TYPE_COLORS = {
    "COMPOUND": "#3b82f6", "LIGAND": "#3b82f6",     # Blue
    "PROTEIN": "#ef4444", "TARGET": "#ef4444",       # Red
    "STRUCTURE": "#22c55e", "PDB": "#22c55e",         # Green
    "ENZYME": "#f97316",                               # Orange
    "GENE": "#a855f7",                                 # Purple
    "PATHWAY": "#eab308",                              # Yellow
    "PATENT": "#f59e0b",                               # Amber
    "PUBLICATION": "#06b6d4",                          # Cyan
    "DISEASE": "#ec4899",                              # Pink
    "TOXICITY": "#14b8a6",                             # Teal
    "ONTOLOGYTERM": "#f43f5e",                         # Rose
    "REACTION": "#0ea5e9",                             # Sky
    "DRUG": "#8b5cf6",                                 # Violet
    "ORGANISM": "#84cc16",                             # Lime
}
_search_slots = asyncio.Semaphore(MAX_CONCURRENT_SEARCHES)

def _parse_flag(raw: str) -> bool:
    """Read a boolean the way an operator types it into a dashboard.

    Deliberately forgiving, because these values are set by hand in Render's
    environment fields where nothing validates them and a misread value is
    silent: the search still runs, it just quietly keeps doing the expensive
    thing the operator asked it to stop. So quotes that survive a copy-paste
    (`SEARCH_ENRICH_IMAGES="0"`) are stripped, surrounding whitespace is
    ignored, and case does not matter. A value that is none of the recognised
    false spellings keeps the feature on, which is the safe direction: the
    default behaviour is unchanged, and only an explicit switch turns a feature
    off.
    """
    value = raw.strip().strip("\"'").strip().lower()
    return value not in ("0", "false", "no", "off")


# Download 2D structure images during enrichment? On by default. Set
# SEARCH_ENRICH_IMAGES=0 on a memory-constrained host (Render free tier) to cut
# the peak footprint of a search; the enriched Excel workbook is still produced.
ENRICH_IMAGES = _parse_flag(os.environ.get("SEARCH_ENRICH_IMAGES", "1"))


# ── Per-IP search rate limit ────────────────────────────────────────────────
# Account creation happens in the browser against Supabase directly, so this
# server never observes a sign-up and cannot rate-limit one. Anyone can mint
# unlimited throwaway accounts, each arriving with a fresh free-plan
# allowance. The enforceable chokepoint is the search itself: cap how many
# searches one address can start, which bounds cost regardless of how many
# accounts exist. Lower these with env vars if the container is tight.
IP_SEARCHES_PER_HOUR = int(os.environ.get("SEARCHES_PER_IP_PER_HOUR", "30"))
IP_SEARCHES_PER_HOUR_PAID = int(os.environ.get("PAID_SEARCHES_PER_IP_PER_HOUR", "200"))
_IP_WINDOW_SECONDS = 3600


def _client_ip(http_request) -> str:
    """Best-effort caller IP. Render sets X-Forwarded-For on every request."""
    if http_request is None:
        return "unknown"
    forwarded = http_request.headers.get("x-forwarded-for", "") or ""
    if forwarded:
        return forwarded.split(",")[0].strip()
    real = http_request.headers.get("x-real-ip", "") or ""
    if real.strip():
        return real.strip()
    client = getattr(http_request, "client", None)
    return getattr(client, "host", "") or "unknown"


def _consume_ip_allowance(ip: str, allowance: int) -> bool:
    """Charge one search against this address's hourly budget.

    Returns True when the search may proceed. Fails open on a database
    problem: a broken counter must not take search down, and the per-account
    plan quota is still enforced independently.
    """
    try:
        with closing(sqlite3.connect(str(SEARCH_DB), timeout=10)) as conn, conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS ip_search_window (
                    ip TEXT PRIMARY KEY,
                    window_start REAL NOT NULL,
                    count INTEGER NOT NULL DEFAULT 0
                )
            """)
            now = time.time()
            row = conn.execute(
                "SELECT window_start, count FROM ip_search_window WHERE ip = ?", (ip,)
            ).fetchone()
            if row is None or (now - row[0]) >= _IP_WINDOW_SECONDS:
                conn.execute(
                    "INSERT INTO ip_search_window (ip, window_start, count) VALUES (?, ?, 1) "
                    "ON CONFLICT(ip) DO UPDATE SET window_start = excluded.window_start, count = 1",
                    (ip, now),
                )
                return True
            if row[1] >= allowance:
                return False
            conn.execute(
                "UPDATE ip_search_window SET count = count + 1 WHERE ip = ?", (ip,)
            )
            return True
    except Exception:
        LOG.warning("IP rate-limit check failed; allowing the search", exc_info=True)
        return True


def _mark_interrupted(reason: str):
    """Fail any job stuck in queued/running.

    Called on startup and shutdown. If the container was OOM-killed or
    restarted, the in-memory `searches` dict is fresh, so this mostly covers
    jobs that died with the previous process — those are wiped here too via
    the DB, but the primary purpose is honest state on graceful restarts.
    """
    for state in searches.values():
        if state.get("status") in ("queued", "running"):
            state["status"] = "failed"
            state["error"] = reason
            state["progress"] = f"Interrupted: {reason}"
            _save_search(state)


@app.on_event("startup")
async def _on_startup():
    _mark_interrupted(_INTERRUPTED_REASON)


@app.on_event("shutdown")
async def _on_shutdown():
    _mark_interrupted("server is shutting down")


# ── Models ───────────────────────────────────────────────────────────────────

class SearchRequest(BaseModel):
    query: str
    query_type: str = "auto"
    hops: int = 1
    export_dir: Optional[str] = None


def _contained_export_dir(search_id: str, clean_q: str, requested: Optional[str]) -> str:
    """Resolve the output directory, refusing anything outside EXPORTS_DIR.

    `export_dir` arrives from the client and is handed to the engine as its
    output directory, then read back through the graph endpoint. Taken
    verbatim it is an arbitrary-directory-write and arbitrary-file-read
    primitive for any signed-in user, so a path that resolves outside our own
    exports root is ignored in favour of the generated default.

    Kept permissive *within* the root so a caller that deliberately places an
    export in a subdirectory still works.
    """
    root = EXPORTS_DIR.resolve()
    if requested:
        try:
            candidate = Path(requested).resolve()
        except (OSError, ValueError):
            candidate = None
        if candidate is not None and candidate.parent == root:
            try:
                candidate.mkdir(mode=0o700)
                return str(candidate)
            except FileExistsError:
                pass  # Never reuse a previous run's private directory.
        LOG.warning("Ignored invalid export directory for search %s", search_id)
    return str(root / f"{search_id}_{clean_q}")


def _export_dir_is_safe(export_dir: str) -> bool:
    """True when a stored export_dir is still inside EXPORTS_DIR. Defence in
    depth for state written before this was enforced."""
    if not export_dir:
        return False
    try:
        root = EXPORTS_DIR.resolve()
        candidate = Path(export_dir).resolve()
    except (OSError, ValueError):
        return False
    return candidate == root or root in candidate.parents


def _require_search_owner(search_id: str, state: dict, http_request: Optional[Request]) -> None:
    """A search belongs to the account that started it.

    Search ids are eight hex characters, so they are enumerable. Anonymous
    searches (only possible while REQUIRE_AUTH is off) carry no owner and stay
    readable; anything owned is readable only by its owner. 404 rather than 403
    so the response does not confirm that someone else's search exists.
    """
    owner_id = state.get("owner_user_id")
    if owner_id is None and billing_store is not None:
        try:
            owner_id = billing_store.get_search_owner(search_id)
        except Exception as exc:
            LOG.warning("Ownership lookup failed for %s: %s", search_id, exc.__class__.__name__)
            raise HTTPException(503, "Ownership unavailable") from exc
    if owner_id is None:
        if billing_store is None:
            raise HTTPException(503, "Ownership unavailable")
        # An actual unowned legacy guest row is distinct from a failed lookup.
        return
    try:
        user = _billing.auth.current_user_optional(http_request) if _billing else None
    except Exception:
        user = None
    if user is not None and int(user["id"]) == int(owner_id):
        return
    raise HTTPException(status_code=404, detail="Search not found")








def _public_line(line):
    return re.sub(r"(?<!\w)(?:[A-Za-z]:[\\/]|/|gs://)\S+", "[path]", str(line))


def _clean_status(d: dict) -> dict:
    """Strip empty/None fields and convert truncated log strings to empty lists."""
    out = {}
    for k, v in d.items():
        if v is None:
            continue
        if k == "log" and isinstance(v, list):
            out[k] = [_public_line(x) for x in v]
        elif k in ("error","progress"):
            out[k] = _public_line(v)
        elif k == "log" and isinstance(v, str):
            out[k] = []
        elif k == "export_files" and (not v or (isinstance(v, list) and not v)):
            continue
        else:
            out[k] = v
    return out


class SearchStatus(BaseModel):
    """Public search status. Empty fields are omitted on the wire."""
    search_id: str
    query: str
    # The UI labels a run "2-hop expansion" and reopens it with the type it was
    # started with, so both must survive the response model. Without them the
    # card read "ibuprofen -hop" on the Docker path.
    query_type: str = "auto"
    hops: int = 1
    status: str  # queued | running | completed | failed
    progress: Optional[str] = None
    # Which of the engine's own pipeline steps is running (1..step_total), and
    # the title the engine printed for it. Taken from the engine's output, so
    # the UI shows the work that is actually happening rather than a guess.
    step: Optional[int] = None
    step_total: Optional[int] = None
    step_label: Optional[str] = None
    log: list[str] = []
    export_files: list[dict] = []
    created_at: str = ""
    elapsed_seconds: Optional[float] = None
    error: Optional[str] = None
    # Durable archive in Google Cloud Storage, when one was made.
    storage: Optional[dict] = None


# ── Background Search Runner ─────────────────────────────────────────────────

# A silent search is not automatically a dead one. The engine prints between
# steps, and long connector batches can be quiet for minutes on a throttled
# free-tier CPU while still finishing, so silence alone must not throw a search
# away. STALL_POLL_SECONDS is how often the engine's CPU time is sampled;
# STALL_TIMEOUT is how long it must be silent *and* idle before it is killed;
# MAX_SEARCH_SECONDS is the ceiling that applies however busy it is.
#
# Both limits are set generously for the memory-constrained free tier, where a
# large query is slow rather than hung and a premature kill throws away real
# work: a genuinely dead process is rare, and the ceiling still guarantees a
# search slot is released. Both limits read from the environment so a host sets
# its own budget rather than living with a number compiled in for a smaller one.
# MAX_SEARCH_SECONDS = 0 removes the wall clock entirely: a search that keeps
# printing or burning CPU then runs until it finishes, however long it takes.
# The idle detector still applies, so a genuinely wedged engine is cleaned up.
STALL_POLL_SECONDS = 10.0
STALL_TIMEOUT = float(os.environ.get("STALL_TIMEOUT_SECONDS", "1500"))
MAX_SEARCH_SECONDS = float(os.environ.get("MAX_SEARCH_SECONDS", "3000"))


def _process_cpu_seconds(pid: int) -> Optional[float]:
    """Total CPU seconds a process has used, or None if that cannot be read.

    The watchdog needs to tell "quiet but working" from "dead", and on Linux
    the truthful signal is whether the process is still consuming CPU. Returns
    None where /proc is unavailable or unreadable, which the caller treats as
    "cannot tell" rather than as proof of a stall.
    """
    try:
        with open(f"/proc/{pid}/stat", "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    try:
        # The comm field is parenthesised and may itself contain spaces, so
        # count from the closing bracket: state is field 3, utime 14, stime 15.
        fields = data[data.rindex(b")") + 2:].split()
        ticks = int(fields[11]) + int(fields[12])
        return ticks / os.sysconf("SC_CLK_TCK")
    except (ValueError, IndexError, OSError):
        return None


def _quiet_since_update(quiet_since: float, cpu_now: Optional[float],
                        cpu_last: Optional[float], now: float,
                        saw_output: bool = False) -> float:
    """Reset the quiet timer on either sign of life the sample found.

    Two, because they fail independently. A process that is consuming CPU is
    making progress even while it prints nothing — that is what saves a slow
    search on a throttled container. A process that printed a line is alive even
    if it is parked on a slow connector request using no CPU; measuring only
    output would kill it, and measuring only CPU would too. If CPU time cannot
    be read, that counts as unknown rather than as idle — unknown is not idle.
    """
    if saw_output:
        return now
    if cpu_now is not None and cpu_last is not None and cpu_now > cpu_last:
        return now
    return quiet_since


def _is_stalled(quiet_for: float, running_for: float) -> bool:
    """True when a search subprocess should be killed as stalled.

    Called only after a sample that showed no output; the caller resets the
    quiet timer whenever the engine advances its CPU time, so a process that is
    still working never reaches the threshold. The ceiling is unconditional —
    a process can spin without ever printing, and a search must not hold a
    search slot for ever.
    """
    if MAX_SEARCH_SECONDS > 0 and running_for >= MAX_SEARCH_SECONDS:
        return True
    return quiet_for >= STALL_TIMEOUT

async def run_search_in_background(search_id: str, query: str, query_type: str, hops: int, export_dir: str):
    """Run api/scigraph.py as a subprocess, then enrich, capturing output."""
    state = searches.get(search_id)
    if state is None:
        LOG.error("Background runner: no in-memory state for search_id=%s", search_id)
        return

    # Searches run in parallel up to MAX_CONCURRENT_SEARCHES (see
    # _search_slots). Past that they queue, and only then is it worth saying so.
    if _search_slots.locked():
        state["progress"] = "Waiting for another search to finish..."
    try:
        async with _search_slots:
            await _run_search_locked(search_id, query, query_type, hops, export_dir)
    except asyncio.CancelledError:
        if state["status"] in ("queued","running"):
            state.update(status="failed",error=_INTERRUPTED_REASON,progress="Interrupted")
            _save_search(state)
        raise


async def _run_search_locked(search_id: str, query: str, query_type: str, hops: int, export_dir: str):
    state = searches.get(search_id)
    if state is None:
        LOG.error("Background runner: no in-memory state for search_id=%s", search_id)
        return
    state["status"] = "running"
    state["started_at"] = datetime.now(timezone.utc).isoformat()
    state["updated_at"] = state["started_at"]
    state["log"] = []
    start_time = time.time()
    started_monotonic = time.monotonic()
    _save_search(state)

    # Each search gets its own workspace directory. The engine opens
    # graph.duckdb and cache.sqlite inside it, and DuckDB is a single-writer
    # file: with searches now running in parallel, sharing one workspace made
    # the second engine fail to lock the database and crash. The per-search
    # subdirectory is also what _cleanup_old_exports already expects to find.
    workspace_dir = WORKSPACE_DIR / search_id
    try:
        workspace_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        LOG.warning("Could not create workspace dir for %s: %s", search_id, e)

    # Build CLI command
    cmd = [
        sys.executable,
        str(ENGINE_DIR / "scigraph.py"),
        query,
        "--query-type", query_type,
        "--hops", str(hops),
        "--workspace", str(workspace_dir),
        "--export-dir", export_dir,
        # CLI enrichment is ON by default now; the web layer runs enrich_exports.py
        # itself after the engine so it can parse progress lines — skip it here.
        "--no-enrich",
    ]
    LOG.info("Launching scigraph search search_id=%s hops=%s", search_id, hops)

    # Free the parent's garbage before forking so the child gets maximum headroom.
    import gc
    gc.collect()

    process = read_task = None
    try:
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=str(ENGINE_DIR),
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        LOG.info("search subprocess started pid=%s search_id=%s", process.pid, search_id)
        state["log"].append(
            f"[engine] subprocess started (pid {process.pid}) — waiting for engine banner..."
        )

        assert process.stdout is not None

        # Watchdog. Silence alone is not evidence of a stall: the engine prints
        # between steps, and the free tier's throttled CPU makes a long
        # connector batch slow rather than silent — a 1-hop protein query can
        # spend minutes inside one step and still be three minutes from a
        # finished search. Killing on output alone threw those runs away. So
        # CPU time is sampled too, and only a process that is both silent and
        # no longer using any CPU is treated as stalled. An absolute ceiling
        # still applies, because a process can spin forever without printing.
        stall_detected = False
        output_generation = 0

        log_filter = _UserLogFilter()

        async def _read_output():
            nonlocal output_generation
            async for raw_line in process.stdout:
                output_generation += 1
                line = raw_line.decode("utf-8", errors="replace").rstrip("\n\r")
                if not log_filter.keep(line):
                    LOG.debug("engine[%s] internal diagnostic suppressed", search_id)
                    continue
                state["log"].append(line)
                _update_progress(state, line)

        read_task = asyncio.ensure_future(_read_output())
        quiet_since = time.monotonic()
        last_cpu = _process_cpu_seconds(process.pid)
        seen_output = 0
        while not read_task.done():
            done, _ = await asyncio.wait({read_task}, timeout=STALL_POLL_SECONDS)
            if done:
                break
            now = time.monotonic()
            cpu = _process_cpu_seconds(process.pid)
            saw_output = output_generation != seen_output
            seen_output = output_generation
            quiet_since = _quiet_since_update(quiet_since, cpu, last_cpu, now,
                                              saw_output)
            if cpu is not None:
                last_cpu = cpu
            if _is_stalled(now - quiet_since, now - started_monotonic):
                stall_detected = True
                break

        if stall_detected:
            quiet_for = time.monotonic() - quiet_since
            ran_for = time.monotonic() - started_monotonic
            # Two rules can trip this, and they mean opposite things. The ceiling
            # fires while the engine is still busy, so reporting silence then
            # would name a cause the watchdog never observed.
            hit_ceiling = MAX_SEARCH_SECONDS > 0 and ran_for >= MAX_SEARCH_SECONDS
            LOG.error("search subprocess killed (%s) after %.0fs, quiet for %.0fs "
                      "— pid=%s",
                      "time limit" if hit_ceiling else "no progress",
                      ran_for, quiet_for, process.pid)
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
            state["status"] = "failed"
            if hit_ceiling:
                state["error"] = (
                    "This search was stopped because it ran past the "
                    f"{MAX_SEARCH_SECONDS / 60:g}-minute time limit for a single query. "
                    "The engine was still working when it was stopped, so nothing is "
                    "broken — this query is just larger than this container finishes "
                    "inside that budget. Raise MAX_SEARCH_SECONDS (or set it to 0 for no "
                    "time limit) to let it run to completion, or ask for fewer hops."
                )
            else:
                state["error"] = (
                    "This search was stopped because the engine stopped making progress: "
                    f"it printed nothing for {STALL_TIMEOUT / 60:g} minutes while using "
                    "no CPU. That is a wedged engine rather than a slow query — run it "
                    "again, and if it repeats the log above shows the step it died in."
                )
            state["progress"] = (
                "Failed: time limit reached" if hit_ceiling
                else "Failed: engine stalled")
            if hit_ceiling:
                state["log"].append(
                    f"[engine] stopped at the {MAX_SEARCH_SECONDS / 60:g}-minute time "
                    f"limit ({ran_for:.0f}s total) while still working — subprocess "
                    "killed. The query outran the time budget, it did not crash. Set "
                    "MAX_SEARCH_SECONDS=0 to remove the limit."
                )
            else:
                state["log"].append(
                    f"[engine] no output for {quiet_for:.0f}s with no CPU advance "
                    f"({ran_for:.0f}s total) — subprocess killed. The engine wedged "
                    "rather than running long."
                )
            state["elapsed_seconds"] = time.time() - start_time
            _save_search(state)
            _discard_failed_export(export_dir)
            return

        await read_task
        await process.wait()
        rc = process.returncode

        if rc == 0:
            # --- Run enrichment pipeline ---
            state["progress"] = "🧪 Enriching compounds with PubChem & CrossRef..."
            state["log"].append("")
            state["log"].append("═" * 60)
            state["log"].append("  Starting Enrichment Pipeline (PubChem SMILES / CrossRef metadata)")
            state["log"].append("═" * 60)
            folder = Path(export_dir)
            if not _usable_graph(folder):
                raise ValueError("Missing graph output")
            ready = await _build_workbook(folder)
            if not ready:
                state["log"].append("[Source] Workbook | Partial · Retry Excel above the results. No search charged.")
                state["error"] = _PARTIAL_BOOK

            # --- Finalize ---
            state["status"] = "completed"
            state["updated_at"] = datetime.now(timezone.utc).isoformat()
            state["elapsed_seconds"] = time.time() - start_time
            state["export_files"] = _list_export_files(export_dir, search_id)
            # Archive before saving, so the durable link is present in the state
            # the very first completed poll sees. Best-effort by construction —
            # upload_search_exports swallows its own failures, because a
            # storage problem must never turn a finished search into a failure.
            archived = _gcs.upload_search_exports(
                state.get("owner_user_id"), search_id, state.get("query", ""), export_dir
            ) if _gcs else None
            if archived:
                state["storage"] = archived
                state["log"].append(
                    f"  ☁ Archived to Google Cloud Storage ({archived['size_display']})")
            enriched_exists = any(f["name"] == "enriched_data.xlsx" for f in state["export_files"])
            if not ready:
                state["progress"] = _PARTIAL_BOOK
            elif enriched_exists:
                state["progress"] = f"✅ Completed in {state['elapsed_seconds']:.1f}s + enriched multi-sheet Excel"
            else:
                state["progress"] = f"✅ Completed in {state['elapsed_seconds']:.1f}s"
            # Persist the initial delivery decision before settling the separate billing store.
            # Recovery of a partial export is free, even after a billing outage.
            state["charge_search"] = int(ready)
            _save_search(state, required=True)
            if ready:
                _record_search_usage(search_id)
        else:
            state["status"] = "failed"
            state["error"] = (
                "The engine stopped before it finished, which is a fault on our "
                f"side rather than a problem with your query (exit code {rc}). "
                "Run the search again — the log above shows how far it got."
            )
            if rc == 4:
                state["error"] = (
                    "No source records retrieved. Check the source messages or try an exact identifier. "
                    "An unavailable source can also cause this result."
                )
            _discard_failed_export(export_dir)
            state["elapsed_seconds"] = time.time() - start_time
            _save_search(state)

    except asyncio.CancelledError:
        if process and process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
        raise
    except Exception as e:
        # A failed state write must not destroy an already delivered graph.
        delivered = state.get("status")=="completed"
        state["status"] = "failed"
        state["error"] = "Search failed. Please try again."
        state["elapsed_seconds"] = time.time() - start_time
        _save_search(state)
        if not delivered:
            _discard_failed_export(export_dir)
    finally:
        if read_task and not read_task.done():
            read_task.cancel()
            await asyncio.gather(read_task, return_exceptions=True)


class _UserLogFilter:
    """Decide whether one engine output line belongs in the customer's log.

    A Python traceback or a missing wheel is an operator problem: it needs a
    `pip install`, not a chemist's attention, and printing it in the run log of
    a paid search suggests the product is broken when it is really the build.
    Diagnostic text is suppressed to protect the query. The search
    itself reports the same failure, in words, through `error`. Everything the
    engine prints about the actual work is kept — including warnings, which a
    user does need to see.
    """

    _TRACEBACK_START = "Traceback (most recent call last)"
    _FRAME = re.compile(r'^\s+File "')
    _EXCEPTION = re.compile(r"^[A-Za-z_][\w.]*(Error|Exception):")
    _ADVICE = ("Missing critical dependencies", "Please run: pip install")

    def __init__(self) -> None:
        self._in_traceback = False

    def keep(self, line: str) -> bool:
        if self._TRACEBACK_START in line:
            self._in_traceback = True
            return False
        if self._in_traceback:
            # Frames and echoed source are indented; the first unindented line
            # ends the traceback and is the exception itself, judged below.
            if line[:1].isspace() or not line.strip():
                return False
            self._in_traceback = False
        if any(marker in line for marker in self._ADVICE):
            return False
        if self._FRAME.match(line) or self._EXCEPTION.match(line.strip()):
            return False
        return True


# `── Step 2/6: Entity Resolution & Deduplication` — the engine's own step
# headers. Parsing them means the UI can show which part of the pipeline is
# running without inventing phases the engine does not have.
_STEP_HEADER = re.compile(r"──\s*Step\s+(\d+)\s*/\s*(\d+):\s*(.+)$")
# The engine also prints bare section headers, e.g. "[3/6] ENTITIES & ...".
_SECTION_HEADER = re.compile(r"^\s*\[(\d+)\s*/\s*(\d+)\]\s*(.+)$")


def _update_progress(state: dict, line: str):
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    step = _STEP_HEADER.search(line) or _SECTION_HEADER.search(line)
    if step:
        state["step"] = int(step.group(1))
        state["step_total"] = int(step.group(2))
        state["step_label"] = step.group(3).strip().rstrip(":")
        state["progress"] = line.strip()
        return
    if "╔══ Hop" in line:
        state["progress"] = line.strip()
    elif "Pipeline finished" in line or "finished successfully" in line:
        state["progress"] = "✅ Complete!"
    elif "Error" in line or "error" in line.lower():
        state["progress"] = f"⚠️ {line.strip()[:100]}"


_rebuilding = set()
_transfers = {}
_storage_lock = threading.RLock()


def _in_use(directory):
    path = directory.resolve()
    if path in _rebuilding or _transfers.get(path,0):
        return True
    return any(s.get("status") in ("queued","running") and
               (path == (WORKSPACE_DIR / sid).resolve() or
                path == Path(s.get("export_dir") or ".").resolve())
               for sid,s in list(searches.items()))


class _Download(FileResponse):
    async def __call__(self, scope, receive, send):
        folder = Path(self.path).parent.resolve()
        with _storage_lock:
            if not Path(self.path).is_file():
                return await JSONResponse({"detail":"File expired"},status_code=410)(scope,receive,send)
            _transfers[folder] = _transfers.get(folder,0)+1
        try:
            await super().__call__(scope,receive,send)
        finally:
            with _storage_lock:
                _transfers[folder] -= 1
                if not _transfers[folder]:
                    del _transfers[folder]


def _usable_graph(folder):
    import csv
    try:
        for filename,keys in (("nodes.csv",{"uid:ID"}),("edges.csv",{":START_ID",":END_ID",":TYPE"})):
            path = folder/filename
            if path.is_symlink():
                return False
            with path.open(encoding="utf-8-sig",newline="") as f:
                rows=csv.DictReader(f)
                if not keys.issubset(rows.fieldnames or []):
                    return False
                if filename=="nodes.csv" and not any(row.get("uid:ID") for row in rows):
                    return False
        return True
    except (OSError,ValueError,csv.Error):
        return False


def _valid_book(path):
    from openpyxl import load_workbook
    from zipfile import ZipFile
    try:
        with ZipFile(path) as archive:
            if archive.testzip():
                return False
        with closing(load_workbook(path,read_only=True)) as wb:
            expected = {"Summary","Compounds","Inhibitor Activities","All Relations",
                        "Activity Evidence","Publications","PDB Structures","Patents"}
            if not expected.issubset(wb.sheetnames):
                return False
            import csv
            with (path.parent/"edges.csv").open(encoding="utf-8-sig",newline="") as stream:
                edges = sum(1 for _ in csv.DictReader(stream))
            with (path.parent/"nodes.csv").open(encoding="utf-8-sig",newline="") as stream:
                compounds = {row["uid:ID"] for row in csv.DictReader(stream)
                             if "COMPOUND" in (row.get(":LABEL") or "").upper()}
            return (wb["All Relations"].max_row == edges + 1 and
                    wb["Compounds"].max_row == len(compounds) + 1 and
                    wb["Activity Evidence"].max_column == 16)
    except Exception:
        return False


async def _build_workbook(folder):
    """Publish only validated output. Never rewrite a historical workbook."""
    import tempfile
    dest = folder/"enriched_data.xlsx"
    if dest.exists():
        return await asyncio.to_thread(_valid_book,dest)
    try:
        with tempfile.TemporaryDirectory(dir=folder,prefix=".enrich-") as tmp:
            staging = Path(tmp)
            for name in ("nodes.csv","edges.csv"):
                await asyncio.to_thread(shutil.copyfile,folder/name,staging/name)
            proc = await asyncio.create_subprocess_exec(*_enrich_command(tmp),cwd=str(ENGINE_DIR),
                stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
            try:
                code = await asyncio.wait_for(proc.wait(),timeout=max(1,int(os.getenv("ENRICH_TIMEOUT_SECONDS","1800"))))
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            book = staging/dest.name
            if code or not await asyncio.to_thread(_valid_book,book):
                return False
            for item in staging.iterdir():
                if item != book and not (folder/item.name).exists():
                    item.replace(folder/item.name)
            book.replace(dest)
            return True
    except Exception as exc:
        LOG.warning("Workbook unavailable (%s)",type(exc).__name__)
        return False


@app.post("/api/search/{search_id}/retry-workbook")
async def retry_workbook(search_id:str, request:Request):
    state = await asyncio.to_thread(_owned_run,search_id,request)
    folder = Path(state.get("export_dir") or ".").resolve()
    if state.get("status")!="completed" or folder.parent!=EXPORTS_DIR.resolve():
        raise HTTPException(409,"Completed run required")
    with _storage_lock:
        if folder in _rebuilding or _search_slots.locked():
            raise HTTPException(409,"Export busy. Try again shortly.")
        if not _usable_graph(folder):
            raise HTTPException(410,"Graph files unavailable")
        _rebuilding.add(folder)
    try:
        async with _search_slots:
            if not await _build_workbook(folder):
                raise HTTPException(503,"Workbook still unavailable. Your graph is unchanged.")
            state["export_files"] = _list_export_files(str(folder),search_id)
            if state.get("error")==_PARTIAL_BOOK:
                state.update(error=None,progress="Workbook recovered")
            _save_search(state,required=True)
            return {"files":state["export_files"]}
    finally:
        _rebuilding.discard(folder)


def _list_export_files(export_dir: str, search_id: str = "") -> list[dict]:
    """List files in the export directory. Directory missing means nothing to list.

    The `url` carries the search id because a download needs it: the export
    route accepts a signed link or the search's owner, and neither can be
    resolved from a bare filename.
    """
    files: list[dict] = []
    path = Path(export_dir)
    if not export_dir or not path.is_dir() or not _export_dir_is_safe(export_dir):
        return files
    for f in sorted(path.iterdir()):
        if f.is_file() and not f.name.startswith("."):
            try:
                st = f.stat()
            except OSError:
                continue
            files.append({
                "name": f.name,
                "size_bytes": st.st_size,
                "size_display": _format_size(st.st_size),
                "url": (
                    f"/api/exports/{f.name}?search_id={search_id}"
                    if search_id else f"/api/exports/{f.name}"
                ),
            })
    return files


def _format_size(size: int) -> str:
    if size < 0:
        return "0 B"
    for unit in ["B", "KB", "MB"]:
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


# ── API Endpoints ────────────────────────────────────────────────────────────

@app.middleware("http")
async def private_responses(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith(("/api/admin", "/admin/", "/api/search", "/api/shortlists")):
        response.headers["Cache-Control"]="private, no-store"
    return response


@app.get("/api/admin/jobs")
async def academy_jobs(request:Request, status:str="active", ownership:str="all",
                       limit:int=Query(25,ge=1,le=100), offset:int=Query(0,ge=0)):
    from routes_billing import _require_admin
    await asyncio.to_thread(_require_admin,request)
    jobs = []
    for key,state in list(searches.items()):
        current=state.get("status")
        if state.get("error")==_INTERRUPTED_REASON:
            current="interrupted"
        if status=="active" and current not in ("queued","running"):
            continue
        if status not in ("active","all") and status!=current:
            continue
        if current not in ("queued","running","completed","failed","interrupted"):
            continue
        uid = state.get("owner_user_id")
        if uid is None:
            uid = billing_store.get_search_owner(key)
        if ownership=="unowned" and uid is not None or ownership=="registered" and uid is None:
            continue
        elapsed = state.get("elapsed_seconds")
        if current=="running" and state.get("started_at"):
            elapsed=round((datetime.now(timezone.utc)-datetime.fromisoformat(state["started_at"])).total_seconds(),1)
        step=state.get("step")
        jobs.append({"Run":key,"Account":uid if uid is not None else "Unowned",
                     "Status":current,"Started":state.get("started_at"),"Seconds":elapsed,
                     "Phase":f"Step {step}" if current=="running" and isinstance(step,int) else current,
                     "Updated":state.get("updated_at") or state.get("created_at")})
    jobs.sort(key=lambda row:row["Updated"] or "",reverse=True)
    return dict(rows=jobs[offset:offset+limit],total=len(jobs))


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "service": "scigraph-api",
        "analyst_configured": bool(_get_providers()),
        "export_storage": {
            "configured": bool(_gcs and _gcs.is_configured()),
            "provider": "google-cloud-storage",
        },
        "version": "3.2.2",
        # Effective settings, not the raw environment. Both of these are set in
        # the dashboard rather than in the repository, so a search that still
        # downloads images — or one that still dies at the old 5-minute stall —
        # is otherwise impossible to explain without running a search and
        # reading its log. One request answers it.
        "enrich_images": ENRICH_IMAGES,
        "max_concurrent_searches": MAX_CONCURRENT_SEARCHES,
        "watchdog": {
            "poll_seconds": STALL_POLL_SECONDS,
            "stall_timeout": STALL_TIMEOUT,
            "max_search_seconds": MAX_SEARCH_SECONDS,
        },
    }


@app.get("/api/sources")
async def data_sources():
    """Report the connected data sources and their verified status.

    The engine registers a connector for every entry in its catalogue, but most
    of those are placeholders that return nothing. This endpoint reports only
    the implemented connectors, each with the status recorded by the last live
    audit (scripts/audit_data_sources.py -> data_sources_status.json), so the
    interface can state what is actually connected rather than a fixed number.
    """
    try:
        with open(DATA_SOURCES_FILE, "r", encoding="utf-8") as fh:
            status = _json.load(fh)
    except Exception:
        return {
            "available": False,
            "implemented_total": 0,
            "counts": {},
            "groups": [],
            "sources": [],
        }
    status["available"] = True
    return status


@app.post("/api/identity-options")
def identity_options(body: SearchRequest, request: Request):
    """Bounded ChEMBL name lookup only. No job, metering or saved query."""
    _private_user(request)
    import scigraph
    query = body.query.strip()
    kinds = {"ligand":"molecule", "protein":"target"}
    if not query or len(query) > 160 or re.fullmatch(r"CHEMBL[0-9]+",query,re.I):
        return {"options":[], "status":"not queried"}
    options = {}
    warnings = []
    for kind, resource in kinds.items():
        if body.query_type not in (kind, "auto"):
            continue
        try:
            records = []
            for offset in (0,25,50):
                response = _requests.get(f"https://www.ebi.ac.uk/chembl/api/data/{resource}/search.json",
                                         params={"q":query,"limit":25,"offset":offset}, timeout=(2,4))
                response.raise_for_status()
                payload = response.json()
                page = payload[resource+"s"]
                if not isinstance(page,list):
                    raise ValueError()
                records.extend(page[:25])
                if not (payload.get("page_meta") or {}).get("next"):
                    break
            else:
                warnings.append(resource+" list may be partial")
            # Offer source-linked forms of a named parent, never substitute it for a specific salt.
            named_parents = {r.get("molecule_chembl_id") for r in records
                             if kind=="ligand" and (r.get("pref_name") or "").casefold()==query.casefold()}
            for record in records:
                uid = record.get(resource+"_chembl_id","")
                if not re.fullmatch(r"CHEMBL[0-9]+",uid):
                    continue
                name = record.get("pref_name") or ""
                term = query.casefold()
                matches = name.casefold() == term
                if kind == "protein":
                    matches |= bool(scigraph.ChEMBLConnector._symbol_score(record,term))
                    # Keep species-specific family names (e.g. tubulin alpha and beta) distinct.
                    matches |= len(term) >= 4 and term in re.findall(r"[a-z0-9]+",name.casefold())
                else:
                    parent = (record.get("molecule_hierarchy") or {}).get("parent_chembl_id")
                    matches |= bool(parent and parent in named_parents)
                    matches |= re.sub(r"^\((?:r|s|rs|\+|-|±)\)\s*-\s*", "", name.casefold())==term
                    matches |= any(term in ((s.get("molecule_synonym") or "").strip().casefold(),
                                             (s.get("synonyms") or "").strip().casefold())
                                   for s in record.get("molecule_synonyms") or [])
                if matches:
                    options[kind,uid] = dict(id=uid, kind=kind, name=name, species=record.get("organism"),
                        accessions=[x["accession"] for x in record.get("target_components") or [] if x.get("accession")],
                        smiles=(record.get("molecule_structures") or {}).get("canonical_smiles"),
                        parent=(record.get("molecule_hierarchy") or {}).get("parent_chembl_id"))
        except (_requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
            warnings.append(resource+" lookup unavailable")
    return {"options":list(options.values()), "status":", ".join(warnings) or "checked"}


@app.post("/api/search", response_model=SearchStatus)
async def start_search(request: SearchRequest, background_tasks: BackgroundTasks,
                        http_request: Request = None):
    """Start a new knowledge graph search (runs in the background).

    Accounts are enforced: an anonymous caller is refused with 401 unless
    REQUIRE_AUTH=0 reopened the guest tier, and signed-in callers are metered
    against their plan.
    """
    if not request.query or not request.query.strip():
        raise HTTPException(status_code=400, detail="Query is required")
    if request.hops < 1 or request.hops > 4:
        raise HTTPException(status_code=400, detail="Hops must be 1-4")
    if request.query_type not in ("protein", "ligand", "auto"):
        raise HTTPException(status_code=400, detail="query_type must be protein, ligand, or auto")

    user, entitlement = _entitlement_for_request(http_request)
    if http_request is not None and _billing.REQUIRE_AUTH and not user:
        raise HTTPException(401, "Sign in required")
    if _storage_full:
        await asyncio.to_thread(_enforce_storage_limit)
        if _storage_full:
            raise HTTPException(503,"Export storage busy. Retry later.",headers={"Retry-After":"60"})
    active = sum(s.get("status") in ("queued", "running") for s in searches.values())
    if active >= max(1, int(os.environ.get("MAX_ACTIVE_JOBS", "6"))):
        raise HTTPException(429, "Search capacity reached. Try again shortly.", headers={"Retry-After":"60"})

    # Bound work per address. Paid plans get a much larger ceiling so a shared
    # office or campus NAT cannot lock out customers who have already paid.
    plan = (entitlement or {}).get("plan") or "free"
    paid = plan != "free" or (entitlement or {}).get("paid_searches_remaining",0)>0
    allowance = IP_SEARCHES_PER_HOUR_PAID if paid else IP_SEARCHES_PER_HOUR
    ip = _client_ip(http_request)
    if not _consume_ip_allowance(ip, allowance):
        raise HTTPException(
            status_code=429,
            detail={
                "code": "rate_limited",
                "message": (
                    f"Too many searches from this network. This service allows "
                    f"{allowance} searches per hour per address. Please try again later."
                ),
            },
            headers={"Retry-After": str(_IP_WINDOW_SECONDS)},
        )

    search_id = str(uuid.uuid4())[:8]
    with research.transaction(SEARCH_DB) as conn:
        if conn.execute("SELECT 1 FROM searches WHERE search_id=?", (search_id,)).fetchone():
            raise HTTPException(409, "Please retry this search")
    clean_q = re.sub(r"[^a-zA-Z0-9_\-]", "_", request.query.strip())[:30]
    export_dir = _contained_export_dir(search_id, clean_q, request.export_dir)

    state: dict = {
        "search_id": search_id,
        "query": request.query,
        "query_type": request.query_type,
        "hops": request.hops,
        "status": "queued",
        "progress": "Queued...",
        "log": [],
        "export_files": [],
        "export_dir": export_dir,
        "owner_user_id": user["id"] if user else None,
        # Timezone-aware UTC: the browser parses this string directly, and a
        # naive timestamp is read as *local* time there, which shifted every
        # history entry by the viewer's UTC offset.
        "created_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": None,
        "error": None,
    }
    if search_id in searches:
        raise HTTPException(409, "Please retry this search")
    try:
        if user:
            if billing_store.get_search_owner(search_id) is not None:
                raise HTTPException(409, "Please retry this search")
            billing_store.set_search_owner(search_id, user["id"])
            if billing_store.get_search_owner(search_id) != user["id"]:
                raise HTTPException(409, "Please retry this search")
        if not user and billing_store and billing_store.get_search_owner(search_id) is not None:
            raise HTTPException(409, "Please retry this search")
        _save_search(state, required=True)
    except Exception as exc:
        if user and isinstance(exc, billing_store.SearchQuotaReached):
            raise HTTPException(402,detail={"code":"quota_reached","message":"No search credits remaining.",
                                           "upgrade_url":"/pricing/"}) from exc
        if user and isinstance(exc, HTTPException) and exc.status_code == 503:
            billing_store.finalize_search(search_id,False,discard=True)
        raise HTTPException(503, "Cannot persist search ownership") from exc
    searches[search_id] = state

    background_tasks.add_task(
        run_search_in_background,
        search_id, request.query, request.query_type, request.hops, export_dir
    )

    # Brief pause so the reader sees "queued" rather than an immediate start.
    try:
        await asyncio.sleep(0.5)
    except asyncio.CancelledError:
        pass

    return SearchStatus(**_clean_status({
        k: v for k, v in state.items() if k != "export_dir"
    }))


def _private_user(request):
    user = _billing.auth.current_user_optional(request) if _billing else None
    if not user:
        raise HTTPException(401, "Sign in to access private evidence")
    return int(user["id"])


def _owned_run(search_id, request):
    user_id = _private_user(request)
    state = _lookup_run(search_id)
    if not state:
        raise HTTPException(404, "Search unavailable")
    owner = state.get("owner_user_id")
    if owner is None and billing_store:
        owner = billing_store.get_search_owner(search_id)
    if owner is None or int(owner) != user_id:
        raise HTTPException(404, "Search unavailable")
    return state


class Annotation(BaseModel):
    project: str = Field(max_length=80)
    note: str = Field(max_length=2000)


def _notebook(search_id, request):
    state = _owned_run(search_id, request)
    owner = billing_store.get_search_owner(search_id)
    if not owner or state.get("owner_user_id", owner) != owner:
        raise HTTPException(404, "Search unavailable")
    return state, owner


@app.get("/api/search/{search_id}/receipt")
def run_receipt(search_id: str, request: Request):
    state, _ = _notebook(search_id, request)
    import evidence
    result = research.receipt(state, EXPORTS_DIR)
    result["sources"] = evidence.coverage(state)
    return result


@app.get("/api/search/{search_id}/annotation")
def run_annotation(search_id: str, request: Request):
    _, owner = _notebook(search_id, request)
    return research.annotation(SEARCH_DB, owner, search_id)


@app.put("/api/search/{search_id}/annotation")
def save_annotation(search_id: str, request: Request, data: Annotation):
    _, owner = _notebook(search_id, request)
    research.annotate(SEARCH_DB, owner, search_id, data.project, data.note)
    return research.annotation(SEARCH_DB, owner, search_id)


class Selection(BaseModel):
    previous_revision: Optional[str] = Field(default=None,max_length=64)
    rows: list[int] = Field(max_length=500)
    project: str = Field(max_length=120)
    notes: str = Field(max_length=4000)
    fingerprint: str = Field(max_length=64)


def _evidence(search_id, request):
    import evidence
    state = _owned_run(search_id, request)
    folder = Path(state.get("export_dir") or ".").resolve()
    if state["status"] != "completed" or EXPORTS_DIR.resolve() not in folder.parents:
        raise HTTPException(409, "Run unavailable")
    return evidence.read(folder, search_id, state)


@app.get("/api/search/{search_id}/coverage")
def run_coverage(search_id:str, request:Request):
    import evidence
    return evidence.coverage(_owned_run(search_id, request))


class CohortRequest(BaseModel):
    rows: list[int] = Field(max_length=500)
    fingerprint: str = Field(max_length=64)


@app.get("/api/search/{search_id}/cohort")
def preview_cohort(search_id: str, request: Request):
    import evidence
    data = _evidence(search_id, request)
    return dict(fingerprint=data["fingerprint"], preview=evidence.cohort_preview(data["rows"]))


@app.post("/api/search/{search_id}/cohort")
def export_cohort(search_id: str, request: Request, selection: CohortRequest):
    import evidence
    return evidence.cohort_export(_evidence(search_id, request),selection.rows,selection.fingerprint)


@app.get("/api/search/{search_id}/pathways")
def pathway_links(search_id: str, request: Request):
    import discovery
    state = _owned_run(search_id, request)
    folder = Path(state.get("export_dir") or ".").resolve()
    if not _export_dir_is_safe(str(folder)) or folder == EXPORTS_DIR.resolve():
        raise HTTPException(404, "Files unavailable")
    nodes = {n["uid:ID"]:n for n in discovery.records(folder,"nodes.csv")}
    ids = {k for k in nodes if k.startswith("PATHWAY:")}
    rows = []
    linked = set()
    def entry(uid, other="", relation=""):
        node=nodes[uid]
        identifier = node.get("canonical_id") or uid.split(":")[-1]
        rows.append(dict(id=uid, name=node.get("name"), species=node.get("organism") or node.get("species"),
                         mapped=other, relation=relation, accession=identifier))
    for edge in discovery.records(folder,"edges.csv"):
        x,y=edge[":START_ID"],edge[":END_ID"]
        for uid,other in ((x,y),(y,x)):
            if uid in ids:
                linked.add(uid)
                entry(uid, other, edge.get(":TYPE"))
    for uid in sorted(ids-linked):
        entry(uid)
    return dict(query=state.get("query"),rows=rows)


@app.get("/api/search/{search_id}/evidence")
def run_evidence(search_id: str, request: Request):
    import evidence
    data = _evidence(search_id, request)
    saved = evidence.snapshot(SEARCH_DB, _private_user(request), search_id)
    data["saved"] = evidence.restore_selection(data, saved)
    data["revision"] = evidence.revision(saved)
    return JSONResponse(data, headers={"Cache-Control": "private, no-store"})


class MeasurementExport(BaseModel):
    rows: list[int] = Field(min_length=1,max_length=1048575)
    fingerprint: str = Field(max_length=64)
    scope: str = Field(pattern="^(selected|filtered)$")


@app.post("/api/search/{search_id}/measurements.xlsx")
def measurement_export(search_id: str, request: Request, selection: MeasurementExport):
    import evidence
    data = _evidence(search_id, request)
    rows = evidence.chosen_rows(data,selection.rows,selection.fingerprint)
    return evidence.download(dict(data,rows=rows),selection.scope.title()+" evidence")


@app.put("/api/search/{search_id}/shortlist")
def save_evidence(search_id: str, request: Request, selection: Selection):
    import evidence
    data = _evidence(search_id, request)
    return evidence.save(SEARCH_DB, _private_user(request), search_id, data, selection)


@app.get("/api/shortlists")
def private_list(request: Request):
    import evidence
    return JSONResponse(evidence.projects(SEARCH_DB, _private_user(request)),
                        headers={"Cache-Control":"private, no-store"})


@app.get("/api/shortlists/{search_id}/excel")
def private_excel(search_id: str, request: Request):
    import evidence
    saved = evidence.snapshot(SEARCH_DB, _private_user(request), search_id)
    if not saved:
        raise HTTPException(404, "No saved selection")
    return evidence.download(saved)


@app.get("/api/search/{search_id}/discovery")
def discovery_data(search_id: str, request: Request):
    import discovery
    state = _owned_run(search_id, request)
    return JSONResponse(discovery.study(state, EXPORTS_DIR), headers={"Cache-Control":"private, no-store"})


@app.get("/api/search/{search_id}/molecule/{index}/{mode}")
def structure_data(search_id: str, index: int, mode: str, request: Request):
    from fastapi.responses import Response
    import discovery
    state = _owned_run(search_id, request)
    compounds = discovery.study(state, EXPORTS_DIR)["compounds"]
    if not 0 <= index < len(compounds):
        raise HTTPException(404, "Unknown compound")
    smiles = compounds[index]["smiles"]
    headers = {"Cache-Control":"private, no-store"}
    if mode == "svg":
        return Response(discovery.svg(smiles), media_type="image/svg+xml", headers=headers)
    if mode == "3d":
        return JSONResponse(discovery.conformer(smiles), headers=headers)
    raise HTTPException(404, "Unknown format")


@app.post("/api/search/{search_id}/papers")
def literature(search_id: str, request: Request):
    import discovery
    state = _owned_run(search_id, request)
    return JSONResponse(discovery.papers(state["query"], int(time.time()//86400)),
                        headers={"Cache-Control":"private, no-store"})


@app.get("/api/search/{search_id}", response_model=SearchStatus)
async def get_search_status(search_id: str, http_request: Request = None):
    """Get the status of a search."""
    state = _lookup_run(search_id)
    if not state:
        raise HTTPException(status_code=404, detail="Search not found")
    _require_search_owner(search_id, state, http_request)

    if state.get("status") == "completed" and state.get("export_dir"):
        state["export_files"] = _list_export_files(
            state.get("export_dir", ""), search_id)

    # Keep finished searches in memory even when they produced no export files.
    # Dropping them here made a failed run (or a completed run with no files)
    # vanish from History and answer 404 the moment the user reopened it.

    return SearchStatus(**_clean_status({
        k: v for k, v in state.items() if k != "export_dir"
    }))


@app.get("/api/search/{search_id}/log")
async def get_search_log(search_id: str, http_request: Request = None,
                         offset: int = Query(0, ge=0)):
    """Get incremental log output from a search."""
    state = _lookup_run(search_id)
    if not state:
        raise HTTPException(status_code=404, detail="Search not found")
    _require_search_owner(search_id, state, http_request)
    log = state.get("log")
    if isinstance(log, str):
        log = []
    elif not isinstance(log, list):
        log = []
    return {
        "search_id": search_id,
        "status": state["status"],
        "offset": offset,
        "total_lines": len(log),
        "new_lines": [_public_line(x) for x in log[offset:]],
    }


@app.get("/api/search/{search_id}/graph")
async def get_search_graph(search_id: str, http_request: Request = None):
    """Return nodes and edges as Cytoscape.js-compatible JSON for interactive graph visualization."""
    import csv as _csv
    state = _lookup_run(search_id)
    if not state:
        raise HTTPException(status_code=404, detail="Search not found")
    _require_search_owner(search_id, state, http_request)

    export_dir = Path(state.get("export_dir", ""))
    if not _export_dir_is_safe(str(export_dir)):
        raise HTTPException(status_code=404, detail="Graph data not available yet")
    nodes_file = export_dir / "nodes.csv"
    edges_file = export_dir / "edges.csv"

    if not nodes_file.exists() or not edges_file.exists():
        raise HTTPException(status_code=404, detail="Graph data not available yet")

    # A hop-4 graph can hold thousands of entities; a browser canvas cannot draw
    # that usefully and nobody can read it. The CSV is already ordered by the
    # engine's relevance score, so the first N are the ones worth showing — the
    # rest stay in the downloadable exports, and the response says so.
    node_limit, edge_limit = 450, 1200

    nodes: list[dict] = []
    node_total = 0
    kept: set[str] = set()
    try:
        with open(nodes_file, "r", encoding="utf-8", newline="") as f:
            for row in _csv.DictReader(f):
                uid = row.get("uid:ID", "").strip()
                if not uid:
                    continue
                node_total += 1
                if len(nodes) >= node_limit:
                    continue
                kept.add(uid)
                raw_label = (row.get(":LABEL") or "Other").strip()
                # "Entity;Compound" -> "Compound": the useful half of the label.
                kind = raw_label.split(";")[-1] or "Other"
                name = (row.get("name") or uid).strip()
                nodes.append({
                    "data": {
                        "id": uid,
                        "label": name[:48],
                        "name": name,
                        "type": kind,
                        "color": GRAPH_TYPE_COLORS.get(
                            re.sub(r"[^A-Z0-9]", "", kind.upper()), "#6b7280"
                        ),
                        "canonical_id": (row.get("canonical_id") or "").strip(),
                        "cross_references": (row.get("cross_references") or "").strip(),
                        "smiles": (row.get("smiles") or "").strip(),
                        "formula": (row.get("formula") or "").strip(),
                        "molecular_weight": (row.get("molecular_weight") or "").strip(),
                        "bioactivity_summary": (row.get("bioactivity_summary") or "").strip()[:160],
                    }
                })
    except OSError as e:
        LOG.warning("Failed to read graph nodes for search_id=%s: %s", search_id, e)
        raise HTTPException(status_code=500, detail="Graph node read error")

    edges: list[dict] = []
    edge_total = 0
    try:
        with open(edges_file, "r", encoding="utf-8", newline="") as f:
            for row in _csv.DictReader(f):
                src = row.get(":START_ID", "").strip()
                tgt = row.get(":END_ID", "").strip()
                if not src or not tgt:
                    continue
                edge_total += 1
                # An edge to a node outside the window would draw a line to
                # nowhere, so only edges between shown entities are returned.
                if src not in kept or tgt not in kept:
                    continue
                if len(edges) >= edge_limit:
                    continue
                rel = row.get(":TYPE", "interacts")
                activity = row.get("activity_type", "")
                from measurement_score import activity_label, _pchembl_value
                value = activity_label(row)
                score = _pchembl_value(row)
                units = row.get("units", "")
                edge_label = f"{activity} {value} {units}".strip() if value else rel
                edges.append({
                    "data": {
                        "source": src,
                        "target": tgt,
                        "label": edge_label[:48],
                        "relation": rel,
                        "pchembl": str(score) if score is not None else None,
                    }
                })
    except OSError as e:
        LOG.warning("Failed to read graph edges for search_id=%s: %s", search_id, e)
        raise HTTPException(status_code=500, detail="Graph edge read error")

    return {
        "nodes": nodes,
        "edges": edges,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "node_total": node_total,
        "edge_total": edge_total,
        "truncated": len(nodes) < node_total or len(edges) < edge_total,
    }


@app.get("/api/search/{search_id}/patents")
async def search_patents(search_id: str, http_request: Request = None):
    """The patents behind a finished search, as a readable list.

    The graph is where patents were technically present but practically
    invisible: hundreds of grey dots, no numbers, no links. This returns the
    same rows the workbook carries, newest first, so the results screen can
    show what was found without a download.
    """
    import csv as _csv

    if _decision is None:
        raise HTTPException(status_code=501, detail="Patent register unavailable")

    state = _lookup_run(search_id)
    if not state:
        raise HTTPException(status_code=404, detail="Search not found")
    _require_search_owner(search_id, state, http_request)

    export_dir = Path(state.get("export_dir", ""))
    if not _export_dir_is_safe(str(export_dir)):
        raise HTTPException(status_code=404, detail="Patent data not available yet")
    nodes_file = export_dir / "nodes.csv"
    edges_file = export_dir / "edges.csv"
    if not nodes_file.exists() or not edges_file.exists():
        raise HTTPException(status_code=404, detail="Patent data not available yet")

    def rows(path: Path) -> list:
        with open(path, "r", encoding="utf-8", newline="") as handle:
            return list(_csv.DictReader(handle))

    try:
        nodes = rows(nodes_file)
        edges = rows(edges_file)
    except OSError as e:
        LOG.warning("Failed to read patents for search_id=%s: %s", search_id, e)
        raise HTTPException(status_code=500, detail="Patent read error")

    return {"search_id": search_id, **_decision.patent_register(nodes, edges)}


@app.get("/api/search/{search_id}/decision-intel")
async def search_decision_intel(
    search_id: str,
    http_request: Request = None,
    target: str = None,
    min_pchembl: float = None,
):
    """Instant decision intelligence for a finished search.

    A feasibility verdict (efficacy grade from aggregated affinities), IP
    freedom status from the surfaced patents, dark-literature prior-art
    overlap, an MoA evidence storyboard, and vendor-sourcing links — all
    computed offline from the export CSVs, so it is instant and adds no
    egress. Owner-scoped like every other search endpoint.

    `target` restricts every block to one target node and its compounds;
    `min_pchembl` keeps only affinity measurements at or above that value.
    """
    state = _lookup_run(search_id)
    if not state:
        raise HTTPException(status_code=404, detail="Search not found")
    _require_search_owner(search_id, state, http_request)

    export_dir = state.get("export_dir", "")
    if not export_dir or not Path(export_dir).exists():
        raise HTTPException(
            status_code=404, detail="Decision intelligence is not available for this search"
        )
    try:
        intel = await asyncio.to_thread(_decision.decision_intel,
            export_dir,
            state.get("query", ""),
            target=target or None,
            min_pchembl=min_pchembl,
        )
    except Exception as exc:  # pragma: no cover - defensive
        LOG.warning("Decision intel failed for %s: %s", search_id, exc)
        raise HTTPException(status_code=500, detail="Decision intelligence computation failed")
    if intel is None:
        raise HTTPException(
            status_code=404, detail="Decision intelligence is not available for this search"
        )
    intel["search_id"] = search_id
    return intel


class CompoundView(BaseModel):
    target: Optional[str] = None
    min_pchembl: Optional[float] = None
    order: list[str] = Field(min_length=1, max_length=1048575)


@app.post("/api/search/{search_id}/compound-view")
def compound_view(search_id: str, view: CompoundView, request: Request):
    state = _owned_run(search_id, request)
    folder = state.get("export_dir")
    if state.get("status") != "completed" or not folder or not _export_dir_is_safe(folder):
        raise HTTPException(404, "Completed run unavailable")
    result = _decision.decision_intel(folder, state.get("query", ""),
                                      target=view.target or None, min_pchembl=view.min_pchembl)
    rows = result["feasibility"]["compounds"] if result else []
    by_id = {row["uid"]: row for row in rows}
    if len(view.order) != len(rows) or len(rows) != len(by_id) or set(view.order) != by_id.keys():
        raise HTTPException(409, "Table changed. Refresh the run.")
    import evidence
    # Derived enrichment may use name lookups. Only export structures recorded for this exact graph ID.
    structures = {r["uid:ID"]:(r.get("smiles") or "").strip()
                  for r in evidence.records(Path(folder),"nodes.csv") if r["uid:ID"] in by_id}
    return evidence.compound_workbook(dict(by_id[uid],smiles=structures.get(uid,"")) for uid in view.order)


@app.get("/api/search/{search_id}/cloud-link")
async def search_cloud_link(search_id: str, http_request: Request = None):
    """Mint a fresh, time-limited download link for a search's archive.

    Only the object name is kept with the search, so links can expire without
    the search ever losing the ability to produce a fresh one. Owner-scoped
    like every other search endpoint.
    """
    state = _lookup_run(search_id)
    if not state:
        raise HTTPException(status_code=404, detail="Search not found")
    _require_search_owner(search_id, state, http_request)

    stored = (state.get("storage") or {}).get("object")
    if not stored:
        raise HTTPException(
            status_code=404,
            detail="This search has no archived copy. Use the direct downloads.",
        )
    url = _gcs.signed_url(stored) if _gcs else None
    if not url:
        raise HTTPException(
            status_code=503,
            detail="Cloud storage is unavailable right now. Try the direct downloads.",
        )
    return {
        "url": url,
        "expires_in": _gcs.SIGNED_URL_TTL_SECONDS,
        "object": stored,
        "size_display": (state.get("storage") or {}).get("size_display"),
    }


@app.get("/api/search/{search_id}/export-link")
async def search_export_link(
    search_id: str,
    filename: str = Query(..., alias="file", min_length=1),
    base_url: Optional[str] = Query(None),
    http_request: Request = None,
):
    """Mint a signed, expiring URL for one export file.

    This is what makes "open directly in Cytoscape" possible: Cytoscape imports
    a network from a URL but cannot send the browser's session cookie, so the
    owner asks this endpoint for a capability URL and pastes that into
    File -> Import -> Network from URL.
    """
    state = _lookup_run(search_id)
    if not state:
        raise HTTPException(status_code=404, detail="Search not found")
    _require_search_owner(search_id, state, http_request)

    filename = filename.strip()
    if not filename or filename in (".", ".."):
        raise HTTPException(status_code=400, detail="Invalid filename")
    if Path(filename).parts != (filename,):
        raise HTTPException(status_code=400, detail="Invalid filename")

    export_dir = Path(state.get("export_dir", ""))
    target = export_dir / filename
    if not target.is_file():
        raise HTTPException(
            status_code=404, detail=f"File not found: {filename}"
        )

    origin = (base_url or "").strip().rstrip("/")
    if origin:
        # Only a bare web origin is accepted, so a link can never be minted
        # that points somewhere the owner did not intend.
        parsed = urlparse(origin)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.netloc
            or parsed.path not in ("", "/")
            or parsed.query
            or parsed.fragment
        ):
            raise HTTPException(
                status_code=400,
                detail="base_url must be an http(s) origin, e.g. https://app.example.com",
            )
    else:
        origin = _public_origin(http_request)

    expires_at = int(time.time()) + EXPORT_LINK_TTL_SECONDS
    signature = _export_link_signature(search_id, filename, expires_at)
    path = (
        f"/api/exports/{quote(filename)}?search_id={quote(search_id)}"
        f"&expires={expires_at}&signature={signature}"
    )
    return {
        "file": filename,
        "path": path,
        "url": f"{origin}{path}" if origin else path,
        "expires_at": expires_at,
        "expires_in": EXPORT_LINK_TTL_SECONDS,
    }


@app.get("/api/exports/{filename:path}")
async def download_export(
    filename: str,
    search_id: Optional[str] = Query(None),
    expires: Optional[int] = Query(None),
    signature: Optional[str] = Query(None),
    http_request: Request = None,
):
    """Download an export file.

    Two ways in, and no third:
      * a signed link (search_id + expires + signature), which is how Cytoscape
        and notebooks fetch a result — neither carries a session;
      * the search's owner, signed in.

    Every export lives inside one search's directory, so a request with neither
    is refused rather than scanning every account's directory for a file of
    that name.
    """
    filename = filename.strip()
    if not filename or filename in (".", ".."):
        raise HTTPException(status_code=400, detail="Invalid filename")
    safe = Path(filename)
    if safe.parts != (filename,):
        raise HTTPException(status_code=400, detail="Invalid filename")

    if not search_id:
        raise HTTPException(
            status_code=403,
            detail="Use a signed export link, or sign in as the search's owner.",
        )

    state = _lookup_run(search_id)
    if state is None:
        raise HTTPException(status_code=404, detail=f"File not found: {filename}")

    if expires is not None or signature:
        if expires is None or not signature:
            raise HTTPException(
                status_code=403,
                detail="A signed link needs search_id, expires and signature.",
            )
        if not _export_link_is_valid(search_id, filename, expires, signature):
            raise HTTPException(
                status_code=403,
                detail="This export link has expired or is not valid for this file.",
            )
    else:
        # A present, valid signature is proof on its own; without one the caller
        # has to be the account the search belongs to.
        _require_search_owner(search_id, state, http_request)

    file_path = Path(state.get("export_dir", "")) / filename
    if not _export_dir_is_safe(str(state.get("export_dir", ""))):
        raise HTTPException(status_code=404, detail=f"File not found: {filename}")
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {filename}")

    return _Download(
        path=str(file_path),
        filename=filename,
        media_type=_guess_mime(filename),
        headers={
            # The file is private to this search; never let a shared cache hold
            # it, and never let a browser guess a different type and render a
            # downloaded graph as a page.
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.get("/api/searches")
async def list_searches(limit: int = Query(20, ge=1, le=100), offset: int = 0,
                        http_request: Request = None):
    """List the caller's own recent searches.

    The individual search endpoints are owner-scoped, but this listing was not:
    it answered any caller — including a signed-out one — with every account's
    queries and ids. Queries are customer data and ids are enumerable, so this
    now answers with the caller's own history and nothing else.
    """
    try:
        user = _billing.auth.current_user_optional(http_request) if _billing else None
    except Exception:
        user = None
    if user is None:
        return []

    uid = user["id"]
    # Fetch ownership in one query. The two stores need not share a database.
    owned = await asyncio.to_thread(billing_store.db.query_all,
        "SELECT search_id FROM search_owners WHERE user_id=? ORDER BY created_at DESC",(uid,))
    ids = {row["search_id"] for row in owned}
    current = {key:s for key,s in list(searches.items()) if s.get("owner_user_id")==uid
               or (s.get("owner_user_id") is None and key in ids)}
    missing = list(ids-current.keys())
    index = {key:s.get("created_at","") or "" for key,s in current.items()}
    with research.transaction(SEARCH_DB) as conn:
        for i in range(0,len(missing),500):
            chunk = missing[i:i+500]
            marks = ",".join("?" for _ in chunk)
            index.update(conn.execute("SELECT search_id,created_at FROM searches WHERE status IN ('completed','failed') AND search_id IN ("+marks+")",chunk))
    ordered = sorted(index,key=lambda k:(index[k],k),reverse=True)
    projects = research.projects(SEARCH_DB,uid)
    mine = []
    offset=max(0,offset)
    for key in ordered[offset:offset+limit]:
        s = current.get(key) or _lookup_run(key)
        if not s:
            continue
        if s.get("status")=="completed" and s.get("export_dir"):
            s = dict(s,export_files=_list_export_files(s["export_dir"],key))
        mine.append({
            "project": projects.get(s["search_id"], ""),
            "search_id": s["search_id"],
            "query": s["query"],
            "hops": s.get("hops"),
            "status": s["status"],
            "progress": s["progress"],
            "created_at": s["created_at"],
            "elapsed_seconds": s["elapsed_seconds"],
            "archived": bool(s.get("storage")),
            "file_count": len(s.get("export_files", [])) if isinstance(s.get("export_files"), list) else 0,
        })
    return mine


@app.on_event("startup")
async def _run_first_cleanup():
    global _cleanup_done
    if not _cleanup_done:
        try:
            _run_storage_cleanup()
            _cleanup_done = True
            LOG.info("Startup cleanup complete")
        except Exception:
            LOG.warning("Startup cleanup failed", exc_info=True)


# ── Static UI (Next.js static export) ──────────────────────────────────────────
# The UI is built with `output: 'export'` and copied to ui-out/. FastAPI serves
# it directly, so the container runs ONLY Python — the exact process layout
# that ran fine on the 512MB free tier before the UI was combined in via Node.
STATIC_DIR = Path(
    os.environ.get("STATIC_DIR", str(Path(__file__).resolve().parent.parent / "ui-out"))
)

# ── AI Analyst (ported from app/api/analyze/route.ts) ────────────────────────

# Provider keys come from the environment only.
#
# They used to be committed here as built-in fallbacks "so the deployed app
# works with zero environment configuration". That put live credentials in a
# public repository history, and deleting them from HEAD does not revoke them:
# each key must also be rotated in its provider console. A deployment that has
# been given no key now reports the analyst as unconfigured (HTTP 503) instead
# of spending a credential nobody can see.
#
#   OPENCODE_API_KEY        OpenCode Zen
#   AGENTROUTER_API_KEY     AgentRouter
#   GEMINI_API_KEY          Google AI Studio (GOOGLE_AI_STUDIO_API_KEY also read)

_COOLDOWN_S = 300.0  # 5 minutes
_provider_cooldowns: dict[str, float] = {}


def _cooling_down(name: str) -> bool:
    until = _provider_cooldowns.get(name)
    if not until:
        return False
    if time.monotonic() > until:
        _provider_cooldowns.pop(name, None)
        return False
    return True


def _trip_breaker(name: str) -> None:
    _provider_cooldowns[name] = time.monotonic() + _COOLDOWN_S


def _is_permanent_failure(status: int, body: str) -> bool:
    if status in (401, 403):
        return True
    return bool(re.search(r"unauthorized client|invalid.{0,20}key|expired", body, re.I))


def _is_transient_error(text: str) -> bool:
    return bool(
        re.search(
            r"\b502\b|\b503\b|\b529\b|\b429\b|overloaded|temporarily|timeout|rate.?limit",
            text,
            re.I,
        )
    )


def _extract_provider_error(data) -> Optional[str]:
    """OpenCode Zen wraps errors inside HTTP 200 bodies — detect them."""
    if not isinstance(data, dict):
        return None
    err = data.get("error") or (data if data.get("type") == "error" else None)
    if not err:
        return None
    if isinstance(err, str):
        return err
    msg = err.get("message") or err.get("type") or "unknown provider error"
    return str(msg)


def _get_providers() -> list[dict]:
    providers: list[dict] = []

    # OpenCode Zen — primary. Only models the free tier actually serves to
    # third-party callers belong here: the nemotron free models answer HTTP 403
    # "OpenCode's free tier can only be used from within OpenCode", and
    # deepseek-v4-flash-free answers 400 "Model is unavailable". Listing them
    # cost three dead round-trips on every request and then failed anyway.
    oc_key = (os.environ.get("OPENCODE_API_KEY") or "").strip()
    if oc_key:
        oc_models = [os.environ.get("OPENCODE_MODEL") or "space-bunny-free"]
        for model in oc_models:
            providers.append(
                {
                    "name": f"opencode:{model}",
                    "url": "https://opencode.ai/zen/v1/chat/completions",
                    "model": model,
                    "api_key": oc_key,
                    "auth_styles": ["bearer"],
                    # Free tier requires a session header; fresh id per request.
                    "extra_headers": lambda: {
                        "x-opencode-session": f"cde-{uuid.uuid4()}"
                    },
                    # Nemotron models leak chain-of-thought; ask for direct answers.
                    "system_suffix": " Answer directly and concisely — do not show your reasoning steps.",
                }
            )

    # AgentRouter (OpenAI-compatible). Datacenter IPs are usually rejected,
    # so in production this trips the breaker and the next provider takes over.
    ar_key = (os.environ.get("AGENTROUTER_API_KEY") or "").strip()
    if ar_key:
        providers.append(
            {
                "name": "agentrouter",
                "url": "https://agentrouter.org/v1/chat/completions",
                "model": os.environ.get("AGENTROUTER_MODEL") or "gpt-4o-mini",
                "api_key": ar_key,
                "auth_styles": ["bearer"],
            }
        )

    # Google Gemini. Only Bearer is offered: this OpenAI-compatible endpoint
    # rejects x-goog-api-key with HTTP 400 "Missing or invalid Authorization
    # header", so trying that style only produced a misleading final error.
    gemini_key = (
        os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_AI_STUDIO_API_KEY")
        or ""
    ).strip()
    if gemini_key:
        providers.append(
            {
                "name": "gemini",
                "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                "model": os.environ.get("GEMINI_MODEL") or "gemini-3.6-flash",
                "api_key": gemini_key,
                "auth_styles": ["bearer"],
            }
        )

    return providers


class AnalyzeRequest(BaseModel):
    prompt: str
    context: Optional[str] = None


# One in-flight provider call per account in this process. The database
# conditional charge also enforces the final unit across processes.
_analyst_lock = threading.Lock()
_analyst_pending = set()


@app.post("/api/analyze")
def analyze(request: AnalyzeRequest, http_request: Request = None):
    """AI analysis with multi-provider fallback. Sync endpoint — FastAPI runs
    it in a worker thread, so the blocking `requests` calls never stall the
    event loop that serves search polling.

    Signed-in users are metered here against their plan's analyst allowance.
    Anonymous callers are refused with 401 while accounts are enforced
    (REQUIRE_AUTH=1, the default)."""
    if not request.prompt or not request.prompt.strip():
        raise HTTPException(status_code=400, detail="prompt is required")

    account = _analyst_gate(http_request)
    if not account:
        return _provider_answer(request)
    uid, limit = account
    with _analyst_lock:
        if uid in _analyst_pending:
            raise HTTPException(429, "An analysis is already in progress")
        _analyst_pending.add(uid)
    try:
        answer = _provider_answer(request)
        if isinstance(answer, dict) and answer.get("analysis"):
            try:
                charged = billing_store.db.charge_analyst(uid, limit, datetime.now(timezone.utc).isoformat())
            except Exception as exc:
                raise HTTPException(503, "Metering unavailable") from exc
            if not charged:
                raise HTTPException(402, "Analyst allowance exhausted")
        return answer
    finally:
        with _analyst_lock:
            _analyst_pending.discard(uid)


def _provider_answer(request):

    providers = [p for p in _get_providers() if not _cooling_down(p["name"])]
    if not providers:
        return JSONResponse(
            {"detail": "AI service is not configured. Please try again later.", "fallback": True},
            status_code=503,
        )

    base_system = (
        f"You are a scientific data analysis assistant. Context: {request.context}"
        if request.context
        else "You are a scientific data analysis assistant specializing in chemical knowledge graphs and drug discovery. Be concise and practical."
    )

    last_error = ""
    for provider in providers:
        system_message = base_system + provider.get("system_suffix", "")
        headers_base = {"Content-Type": "application/json"}

        for style in provider["auth_styles"]:
            headers = dict(headers_base)
            if style == "bearer":
                headers["Authorization"] = f"Bearer {provider['api_key']}"
            else:
                headers["x-goog-api-key"] = provider["api_key"]
            if provider.get("extra_headers"):
                headers.update(provider["extra_headers"]())

            payload = {
                "model": provider["model"],
                "messages": [
                    {"role": "system", "content": system_message},
                    {"role": "user", "content": request.prompt},
                ],
                "max_tokens": 2048,
                "temperature": 0.7,
            }

            for attempt in range(1, 4):
                try:
                    res = _requests.post(
                        provider["url"],
                        headers=headers,
                        json=payload,
                        timeout=45,
                    )
                    text = res.text[:2000]
                    try:
                        data = res.json()
                    except ValueError:
                        data = None

                    embedded = _extract_provider_error(data) if isinstance(data, dict) else "Invalid response"

                    if not res.ok or embedded:
                        LOG.warning("AI service returned HTTP %s", res.status_code)
                        if _is_permanent_failure(res.status_code, text):
                            if style == provider["auth_styles"][-1]:
                                _trip_breaker(provider["name"])
                            break
                        if _is_transient_error(text) and attempt < 3:
                            time.sleep(attempt * 0.8)
                            continue
                        break

                    choices = data.get("choices") if isinstance(data, dict) else None
                    first = choices[0] if isinstance(choices, list) and choices else None
                    message = first.get("message") if isinstance(first, dict) else None
                    content = message.get("content") if isinstance(message, dict) else None
                    if not isinstance(content, str) or not content.strip() or message.get("refusal"):
                        break
                    return {
                        "analysis": content,
                        "provider": provider["name"],
                        "model": (data or {}).get("model") or provider["model"],
                        "usage": (data or {}).get("usage"),
                    }
                except _requests.RequestException as exc:
                    LOG.warning("AI service transport failed")
                    if attempt < 3:
                        time.sleep(attempt * 0.8)
                        continue
                    break

    return JSONResponse(
        {"detail": "Analysis unavailable. Please retry later.", "fallback": True},
        status_code=502,
    )


# ── Accounts & payments routes ───────────────────────────────────────────────
# Mounted here, immediately before the SPA catch-all, so /api/account/* and
# /api/billing/* are always matched as API routes.
if billing_router is not None:
    app.include_router(billing_router)


# ── Static UI serving (registered after all API routes) ─────────────────────

if (STATIC_DIR / "_next").is_dir():
    app.mount("/_next", StaticFiles(directory=str(STATIC_DIR / "_next")), name="next-assets")


@app.get("/{full_path:path}", include_in_schema=False)
async def spa(full_path: str):
    """Serve the exported UI: real files when they exist, index.html for
    client-side routes. API routes above match first."""
    if full_path.startswith("api/"):
        raise HTTPException(404, "Unknown API route")
    if full_path:
        candidate = (STATIC_DIR / full_path).resolve()
        try:
            candidate.relative_to(STATIC_DIR.resolve())
        except ValueError:
            candidate = None
        if candidate and candidate.is_file():
            return FileResponse(str(candidate))
        # A static export writes each route as <route>/index.html, so
        # /admin/academics has to resolve to that file rather than fall
        # through to the application shell.
        if candidate and candidate.is_dir() and (candidate / "index.html").is_file():
            resp = FileResponse(str(candidate / "index.html"), media_type="text/html")
            resp.headers["Cache-Control"] = "no-cache"
            return resp

    index = STATIC_DIR / "index.html"
    if index.is_file():
        resp = FileResponse(str(index), media_type="text/html")
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    # Fallback for engine-only deployments (no static UI present)
    html = (
        LANDING_PAGE_HTML
        .replace('class="badge waking" id="health-badge"', 'class="badge ok" id="health-badge"')
        .replace('>Connecting…</span>', '>● Healthy</span>')
        .replace('>⏳ Connecting…</span>', '>● Healthy</span>')
    )
    resp = HTMLResponse(html)
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return resp


# ── Landing Page HTML ────────────────────────────────────────────────────────

LANDING_PAGE_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=5">
<title>Chemical Data Extractor — Scientific Knowledge Graph Platform</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>
  :root {
    --bg: #030712;
    --bg2: #0a0f1e;
    --surface: rgba(17,24,39,0.6);
    --surface2: #1f2937;
    --border: rgba(55,65,81,0.5);
    --accent: #06b6d4;
    --accent2: #0891b2;
    --accent3: #8b5cf6;
    --accent4: #a78bfa;
    --text: #f9fafb;
    --text2: #9ca3af;
    --text3: #6b7280;
    --success: #10b981;
    --warn: #f59e0b;
    --error: #ef4444;
    --glow: rgba(6,182,212,0.15);
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    background: var(--bg);
    color: var(--text);
    min-height: 100vh;
    line-height: 1.6;
    overflow-x: hidden;
    background-image: radial-gradient(ellipse at 20% 50%, rgba(6,182,212,0.03) 0%, transparent 50%),
                      radial-gradient(ellipse at 80% 20%, rgba(139,92,246,0.03) 0%, transparent 50%),
                      radial-gradient(ellipse at 50% 80%, rgba(16,185,129,0.02) 0%, transparent 50%);
    background-attachment: fixed;
  }

  /* ── Animated particle background ── */
  #particles {
    position: fixed;
    inset: 0;
    z-index: 0;
    pointer-events: none;
    overflow: hidden;
  }
  .particle {
    position: absolute;
    border-radius: 50%;
    background: var(--accent);
    opacity: 0;
    animation: float-up linear infinite;
  }
  @keyframes float-up {
    0% { opacity: 0; transform: translateY(100vh) scale(0); }
    10% { opacity: 0.8; }
    50% { opacity: 0.5; }
    90% { opacity: 0.3; }
    100% { opacity: 0; transform: translateY(-10vh) scale(1); }
  }

  /* ── Grid background ── */
  .grid-bg {
    position: fixed;
    inset: 0;
    z-index: 0;
    background-image:
      linear-gradient(rgba(6,182,212,0.06) 1px, transparent 1px),
      linear-gradient(90deg, rgba(6,182,212,0.06) 1px, transparent 1px);
    background-size: 50px 50px;
    pointer-events: none;
  }

  /* ── Header ── */
  .header {
    border-bottom: 1px solid var(--border);
    background: rgba(3,7,18,0.85);
    backdrop-filter: blur(20px);
    -webkit-backdrop-filter: blur(20px);
    position: sticky;
    top: 0;
    z-index: 100;
  }
  .header-inner {
    max-width: 1280px;
    margin: 0 auto;
    padding: 0.75rem 1.5rem;
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .header-brand {
    display: flex;
    align-items: center;
    gap: 0.75rem;
  }
  .header-brand h1 {
    font-size: 1.1rem;
    font-weight: 700;
    color: var(--text);
    letter-spacing: -0.02em;
  }
  .header-brand .version {
    font-size: 0.65rem;
    color: var(--accent);
    font-weight: 600;
    background: rgba(6,182,212,0.1);
    padding: 0.15rem 0.5rem;
    border-radius: 9999px;
    border: 1px solid rgba(6,182,212,0.2);
  }
  .badge {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.3rem 0.75rem;
    border-radius: 9999px;
    font-size: 0.72rem;
    font-weight: 500;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--text2);
    backdrop-filter: blur(10px);
  }
  .badge.ok { border-color: rgba(16,185,129,0.4); color: var(--success); background: rgba(16,185,129,0.08); }
  .badge.waking { border-color: rgba(245,158,11,0.4); color: var(--warn); background: rgba(245,158,11,0.08); }

  /* ── Hero ── */
  .hero {
    text-align: center;
    padding: 5rem 1.5rem 3.5rem;
    position: relative;
    z-index: 1;
    overflow: hidden;
  }
  .hero::before {
    content: '';
    position: absolute;
    top: -200px; left: 50%;
    width: 1000px; height: 600px;
    transform: translateX(-50%);
    background: radial-gradient(ellipse, rgba(6,182,212,0.12) 0%, rgba(139,92,246,0.06) 40%, transparent 70%);
    pointer-events: none;
    animation: hero-glow 6s ease-in-out infinite alternate;
  }
  @keyframes hero-glow {
    0% { opacity: 0.6; transform: translateX(-50%) scale(1); }
    100% { opacity: 1; transform: translateX(-50%) scale(1.1); }
  }
  .hero h2 {
    font-size: clamp(1.75rem, 4vw, 2.5rem);
    font-weight: 600;
    color: var(--text);
    margin-bottom: 0.875rem;
    position: relative;
    letter-spacing: -0.02em;
    line-height: 1.2;
  }
  .hero p {
    color: var(--text2);
    font-size: 1.1rem;
    max-width: 580px;
    margin: 0 auto 2rem;
    position: relative;
    line-height: 1.7;
  }
  .hero-stats {
    display: flex;
    gap: 2.5rem;
    justify-content: center;
    flex-wrap: wrap;
    position: relative;
  }
  .hero-stat {
    text-align: center;
    padding: 1rem;
    border-radius: 12px;
    background: var(--surface);
    border: 1px solid var(--border);
    backdrop-filter: blur(10px);
    min-width: 100px;
    transition: all 0.3s ease;
  }
  .hero-stat:hover {
    border-color: rgba(6,182,212,0.3);
    transform: translateY(-2px);
    box-shadow: 0 8px 25px rgba(6,182,212,0.1);
  }

  .hero-stat .num {
    font-size: 1.6rem;
    font-weight: 600;
    color: var(--accent);
    font-variant-numeric: tabular-nums;
  }
  .hero-stat .label {
    font-size: 0.7rem;
    color: var(--text3);
    text-transform: uppercase;
    letter-spacing: 0.08em;
    font-weight: 600;
    margin-top: 0.25rem;
  }

  /* ── Main layout ── */
  .main {
    max-width: 1280px;
    margin: 0 auto;
    padding: 2rem 1.5rem 3rem;
    display: grid;
    grid-template-columns: 1fr;
    gap: 1.5rem;
    position: relative;
    z-index: 1;
  }
  @media (min-width: 768px) {
    .main { grid-template-columns: 2fr 3fr; }
  }

  /* ── Glass card ── */
  .card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 1.5rem;
    backdrop-filter: blur(20px);
    -webkit-backdrop-filter: blur(20px);
    transition: all 0.3s ease;
    position: relative;
    overflow: hidden;
  }
  .card::before {
    content: '';
    position: absolute;
    top: 0; left: 0; right: 0;
    height: 1px;
    background: linear-gradient(90deg, transparent, rgba(6,182,212,0.3), transparent);
  }
  .card:hover {
    border-color: rgba(6,182,212,0.25);
    box-shadow: 0 8px 32px rgba(6,182,212,0.08), 0 0 60px rgba(6,182,212,0.03);
  }
  .card h3 {
    font-size: 0.8rem;
    font-weight: 600;
    margin-bottom: 1.25rem;
    color: var(--text2);
    text-transform: uppercase;
    letter-spacing: 0.06em;
  }

  /* ── Instruction boxes ── */
  .info-box {
    background: rgba(6,182,212,0.04);
    border: 1px solid rgba(6,182,212,0.12);
    border-radius: 10px;
    padding: 1rem;
    margin-bottom: 1rem;
    transition: all 0.3s ease;
  }
  .info-box:hover {
    border-color: rgba(6,182,212,0.25);
    background: rgba(6,182,212,0.06);
  }
  .info-box .label {
    font-size: 0.65rem;
    font-weight: 700;
    color: var(--accent);
    text-transform: uppercase;
    letter-spacing: 0.08em;
    margin-bottom: 0.6rem;
    display: flex;
    align-items: center;
    gap: 0.4rem;
  }
  .info-box .label::before {
    content: '';
    width: 3px;
    height: 12px;
    background: linear-gradient(180deg, var(--accent), var(--accent3));
    border-radius: 2px;
  }
  .step {
    display: flex;
    gap: 0.6rem;
    margin-bottom: 0.5rem;
    font-size: 0.8rem;
    color: var(--text2);
    line-height: 1.5;
  }
  .step:last-child { margin-bottom: 0; }
  .step-num {
    color: var(--accent);
    font-weight: 800;
    font-size: 0.75rem;
    min-width: 1.2rem;
    flex-shrink: 0;
  }
  .step strong { color: var(--text); font-weight: 600; }
  .hop-row {
    display: flex;
    gap: 0.6rem;
    margin-bottom: 0.4rem;
    font-size: 0.78rem;
    color: var(--text2);
  }
  .hop-row:last-child { margin-bottom: 0; }
  .hop-tag {
    font-family: 'JetBrains Mono', monospace;
    font-weight: 700;
    font-size: 0.72rem;
    min-width: 3.5rem;
    flex-shrink: 0;
  }
  .hop-1 { color: var(--success); }
  .hop-2 { color: var(--accent); }
  .hop-3 { color: var(--accent3); }
  .hop-4 { color: var(--warn); }


  /* ── Example chips ── */
  .examples {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.5rem;
    margin-bottom: 1.25rem;
  }
  .examples-label {
    font-size: 0.72rem;
    color: var(--text3);
    font-weight: 500;
  }
  .example-chip {
    padding: 0.4rem 0.8rem;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: transparent;
    color: var(--text2);
    font-size: 0.78rem;
    font-family: 'JetBrains Mono', monospace;
    cursor: pointer;
    transition: border-color 0.15s ease, color 0.15s ease;
  }
  .example-chip:hover {
    border-color: var(--accent);
    color: var(--accent);
  }
  .exports-empty {
    padding: 2rem 1rem;
    text-align: center;
    color: var(--text3);
    font-size: 0.85rem;
  }

  /* ── Form fields ── */
  .field { margin-bottom: 1rem; }
  .field label {
    display: block;
    font-size: 0.75rem;
    font-weight: 500;
    color: var(--text3);
    margin-bottom: 0.4rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
  }
  .field input, .field select {
    width: 100%;
    padding: 0.75rem 1rem;
    border-radius: 10px;
    border: 1px solid var(--border);
    background: rgba(3,7,18,0.6);
    color: var(--text);
    font-size: 0.9rem;
    font-family: inherit;
    outline: none;
    transition: all 0.2s ease;
    backdrop-filter: blur(5px);
  }
  .field input::placeholder { color: var(--text3); }
  .field input:focus {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px rgba(6,182,212,0.1), 0 0 20px rgba(6,182,212,0.05);
  }
  .field select { cursor: pointer; }

  .type-btns, .hop-btns {
    display: flex;
    gap: 0.5rem;
  }
  .type-btns button, .hop-btns button {
    flex: 1;
    padding: 0.65rem 0.5rem;
    border-radius: 10px;
    border: 1px solid var(--border);
    background: rgba(3,7,18,0.4);
    color: var(--text2);
    font-size: 0.8rem;
    font-weight: 500;
    font-family: inherit;
    cursor: pointer;
    transition: all 0.2s ease;
    backdrop-filter: blur(5px);
  }
  .type-btns button.active, .hop-btns button.active {
    border-color: var(--accent);
    background: rgba(6,182,212,0.1);
    color: var(--accent);
    box-shadow: 0 0 15px rgba(6,182,212,0.1);
  }
  .type-btns button:hover, .hop-btns button:hover:not(.active) {
    border-color: #4b5563;
    color: var(--text);
    background: rgba(31,41,55,0.5);
  }

  .search-btn {
    width: 100%;
    padding: 0.85rem;
    border-radius: 10px;
    border: none;
    font-size: 0.95rem;
    font-weight: 700;
    font-family: inherit;
    cursor: pointer;
    background: var(--accent2);
    color: #fff;
    transition: all 0.3s ease;
    margin-top: 0.75rem;
    position: relative;
    overflow: hidden;
    letter-spacing: 0.01em;
  }
  .search-btn::before {
    content: '';
    position: absolute;
    inset: 0;
    background: linear-gradient(135deg, transparent 30%, rgba(255,255,255,0.15) 50%, transparent 70%);
    transform: translateX(-100%);
    transition: transform 0.6s ease;
  }
  .search-btn:hover::before { transform: translateX(100%); }
  .search-btn:hover {
    transform: translateY(-2px);
    box-shadow: 0 8px 30px rgba(6,182,212,0.3);
    background-position: 100% 0;
  }
  .search-btn:active { transform: translateY(0); }
  .search-btn:disabled { opacity: 0.4; cursor: not-allowed; transform: none; box-shadow: none; }
  .search-btn:disabled::before { display: none; }

  .error-msg {
    margin-top: 0.75rem;
    padding: 0.75rem 1rem;
    border-radius: 10px;
    background: rgba(239,68,68,0.08);
    border: 1px solid rgba(239,68,68,0.2);
    color: var(--error);
    font-size: 0.8rem;
    display: none;
    animation: shake 0.3s ease;
  }
  @keyframes shake {
    0%, 100% { transform: translateX(0); }
    25% { transform: translateX(-4px); }
    75% { transform: translateX(4px); }
  }

  /* ── Progress ── */
  .progress-section { display: none; }
  .progress-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 1rem;
  }
  .progress-header h3 { margin-bottom: 0; }
  .status-pill {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    padding: 0.25rem 0.75rem;
    border-radius: 9999px;
    font-size: 0.7rem;
    font-weight: 600;
    animation: pill-pulse 1.5s ease-in-out infinite;
  }
  @keyframes pill-pulse {
    0%, 100% { opacity: 1; }
    50% { opacity: 0.8; }
  }
  .status-queued { background: rgba(245,158,11,0.12); color: var(--warn); border: 1px solid rgba(245,158,11,0.2); }
  .status-running { background: rgba(6,182,212,0.12); color: var(--accent); border: 1px solid rgba(6,182,212,0.2); }
  .status-completed { background: rgba(16,185,129,0.12); color: var(--success); border: 1px solid rgba(16,185,129,0.2); }
  .status-failed { background: rgba(239,68,68,0.12); color: var(--error); border: 1px solid rgba(239,68,68,0.2); }
  .progress-bar {
    height: 4px;
    background: rgba(31,41,55,0.8);
    border-radius: 4px;
    overflow: hidden;
    margin-bottom: 1rem;
  }
  .progress-bar .fill {
    height: 100%;
    width: 30%;
    background: linear-gradient(90deg, var(--accent2), var(--accent3), var(--accent));
    border-radius: 4px;
    animation: shimmer 2s ease-in-out infinite;
  }
  @keyframes shimmer {
    0% { transform: translateX(-100%); }
    100% { transform: translateX(400%); }
  }
  .progress-text {
    font-size: 0.85rem;
    color: var(--text);
    margin-bottom: 0.75rem;
    font-weight: 500;
  }
  .log-box {
    background: rgba(3,7,18,0.8);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 1rem;
    font-family: 'JetBrains Mono', 'Fira Code', monospace;
    font-size: 0.72rem;
    line-height: 1.7;
    color: var(--text2);
    max-height: 450px;
    overflow-y: auto;
    white-space: pre-wrap;
    word-break: break-all;
  }
  .log-box::-webkit-scrollbar { width: 5px; }
  .log-box::-webkit-scrollbar-track { background: transparent; }
  .log-box::-webkit-scrollbar-thumb { background: #30363d; border-radius: 3px; }

  /* ── Results ── */
  .results-section { display: none; }
  .exports-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(170px, 1fr));
    gap: 0.75rem;
  }
  .export-card {
    background: rgba(3,7,18,0.5);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 0.85rem;
    transition: all 0.2s ease;
  }
  .export-card:hover {
    border-color: var(--accent);
    transform: translateY(-2px);
    box-shadow: 0 4px 15px rgba(6,182,212,0.1);
  }
  .export-card .name {
    font-size: 0.78rem;
    font-weight: 500;
    color: var(--text);
    word-break: break-all;
    margin-bottom: 0.2rem;
  }
  .export-card .size { font-size: 0.7rem; color: var(--text3); }
  .export-card a {
    display: inline-block;
    margin-top: 0.4rem;
    font-size: 0.72rem;
    color: var(--accent);
    text-decoration: none;
    font-weight: 600;
    transition: color 0.2s;
  }
  .export-card a:hover { color: var(--accent3); }

  /* ── Database cards ── */
  .db-cards {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 0.75rem;
    margin-top: 2rem;
    position: relative;
  }
  @media (max-width: 640px) { .db-cards { grid-template-columns: 1fr; } }
  .db-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 1.25rem;
    text-align: center;
    transition: all 0.3s ease;
    backdrop-filter: blur(10px);
  }
  .db-card:hover {
    border-color: rgba(6,182,212,0.3);
    transform: translateY(-3px);
    box-shadow: 0 8px 25px rgba(6,182,212,0.08);
  }
  .db-card .icon { font-size: 2rem; margin-bottom: 0.5rem; }
  .db-card h4 { font-size: 0.85rem; font-weight: 600; color: var(--text); margin-bottom: 0.25rem; }
  .db-card p { font-size: 0.7rem; color: var(--text3); line-height: 1.5; }

  /* ── Idle state ── */
  .idle-state {
    display: flex;
    align-items: center;
    justify-content: center;
    text-align: center;
    padding: 2rem;
  }
  .idle-state .content { max-width: 500px; }
  .idle-state .icon { font-size: 4rem; margin-bottom: 1rem; animation: float 3s ease-in-out infinite; filter: drop-shadow(0 0 20px rgba(6,182,212,0.4)); }
  @keyframes float {
    0%, 100% { transform: translateY(0) rotate(0deg); }
    50% { transform: translateY(-15px) rotate(5deg); }
  }
  .idle-state h3 {
    font-size: 1.2rem;
    font-weight: 700;
    color: var(--text);
    margin-bottom: 0.5rem;
  }
  .idle-state p {
    color: var(--text3);
    font-size: 0.9rem;
    line-height: 1.6;
  }

  /* ── Footer ── */
  .footer {
    text-align: center;
    padding: 3rem 1.5rem;
    color: var(--text3);
    font-size: 0.75rem;
    border-top: 1px solid var(--border);
    position: relative;
    z-index: 1;
    background: rgba(3,7,18,0.5);
    backdrop-filter: blur(10px);
  }
  .footer .brand {
    font-size: 0.85rem;
    font-weight: 600;
    color: var(--text2);
    margin-bottom: 0.5rem;
  }
  .footer .credit {
    margin-top: 0.5rem;
    color: var(--text3);
  }
  .footer .credit strong {
    color: var(--accent);
    font-weight: 600;
  }

  /* ── Responsive ── */
  @media (max-width: 640px) {
    .hero { padding: 3rem 1rem 2rem; }
    .hero h2 { font-size: 1.8rem; }
    .hero p { font-size: 0.95rem; }
    .hero-stats { gap: 1rem; }
    .hero-stat { min-width: 80px; padding: 0.75rem; }
    .hero-stat .num { font-size: 1.4rem; }
    .main { padding: 1rem; }
    .card { padding: 1.25rem; border-radius: 12px; }
    .header-brand h1 { font-size: 0.95rem; }
  }

  /* ── Scroll fade-in ── */
  .fade-in {
    opacity: 0;
    transform: translateY(20px);
    animation: fadeInUp 0.6s ease forwards;
  }
  @keyframes fadeInUp {
    to { opacity: 1; transform: translateY(0); }
  }
  .fade-in:nth-child(2) { animation-delay: 0.1s; }
  .fade-in:nth-child(3) { animation-delay: 0.2s; }
  .fade-in:nth-child(4) { animation-delay: 0.3s; }
</style>
</head>
<body>

<!-- Animated particles -->
<div id="particles"></div>
<div class="grid-bg"></div>

<!-- Header -->
<div class="header">
  <div class="header-inner">
    <div class="header-brand">
      <h1>Chemical Data Extractor</h1>
    </div>
    <span class="badge ok" id="health-badge">● Online</span>
  </div>
</div>

<!-- Hero -->
<div class="hero">
  <h2>Chemical Data Extractor</h2>
  <p>Multi-hop automated discovery engine. Extract chemical compounds, bioactivities, protein targets, and biological pathways from 19+ scientific databases.</p>
  <div class="hero-stats">
    <div class="hero-stat fade-in"><div class="num">19+</div><div class="label">Databases</div></div>
    <div class="hero-stat fade-in"><div class="num">4</div><div class="label">Hop Depth</div></div>
    <div class="hero-stat fade-in"><div class="num">7+</div><div class="label">Export Formats</div></div>
    <div class="hero-stat fade-in"><div class="num">15</div><div class="label">Export Files</div></div>
  </div>
</div>

<!-- Main Content -->
<div class="main">
  <!-- Left: Search Form -->
  <div class="card fade-in">
    <h3>Search Knowledge Graph</h3>

    <div class="examples">
      <span class="examples-label">Try:</span>
      <button class="example-chip" data-q="Aspirin">Aspirin</button>
      <button class="example-chip" data-q="EGFR">EGFR</button>
      <button class="example-chip" data-q="Tubulin">Tubulin</button>
      <button class="example-chip" data-q="P23219">P23219</button>
    </div>

    <div class="field">
      <label>Query</label>
      <input id="query" type="text" placeholder='e.g. "Aspirin", "Tubulin", "EGFR", "P23219"' autofocus>
    </div>
    <div class="field">
      <label>Query Type</label>
      <div class="type-btns">
        <button class="active" data-type="auto">Auto</button>
        <button data-type="protein">Protein</button>
        <button data-type="ligand">Ligand</button>
      </div>
    </div>
    <div class="field">
      <label>Expansion Depth</label>
      <div class="hop-btns">
        <button class="active" data-hops="1">1</button>
        <button data-hops="2">2</button>
        <button data-hops="3">3</button>
        <button data-hops="4">4</button>
      </div>
    </div>
    <button class="search-btn" id="search-btn" onclick="startSearch()">Run Search</button>
    <span id="elapsed" style="display:block;text-align:center;font-size:0.8rem;color:var(--text3);margin-top:0.5rem;font-family:'JetBrains Mono',monospace;"></span>
    <div class="error-msg" id="error-msg"></div>
  </div>

  <!-- Right: Progress + Results + Idle -->
  <div>
    <div class="card progress-section fade-in" id="progress-section">
      <div class="progress-header">
        <h3>Progress</h3>
        <span class="status-pill status-queued" id="status-pill">Queued</span>
      </div>
      <div class="progress-bar"><div class="fill"></div></div>
      <div class="progress-text" id="progress-text">Queued...</div>
      <details open>
        <summary style="font-size:0.78rem;color:var(--text3);cursor:pointer;margin-bottom:0.5rem;font-weight:500;">Live Log</summary>
        <div class="log-box" id="log-box"></div>
      </details>
    </div>

    <div class="card results-section fade-in" id="results-section">
      <h3>Export Files</h3>
      <div class="exports-grid" id="exports-grid"></div>
    </div>

    <!-- Idle state with DB cards -->
    <div id="idle-section">
      <div class="card fade-in">
        <div class="idle-state">
          <div class="content">
            
            <h3>Enter a query to start searching</h3>
            <p>Extract chemical compounds, bioactivities, protein targets, 3D structures, and biological pathways from 19+ scientific databases.</p>
          </div>
        </div>
      </div>
      <div class="db-cards">
        <div class="db-card fade-in">
          
          <h4>Proteins</h4>
          <p>UniProt, PDB, AlphaFold, STRING</p>
        </div>
        <div class="db-card fade-in">
          
          <h4>Compounds</h4>
          <p>PubChem, ChEMBL, ChEBI, BindingDB</p>
        </div>
        <div class="db-card fade-in">
          
          <h4>Pathways</h4>
          <p>KEGG, Reactome, Gene Ontology</p>
        </div>
      </div>
    </div>
  </div>
</div>

<!-- Footer -->
<div class="footer">
  <div class="brand">Chemical Data Extractor</div>
  <div>19 database connectors · Multi-hop graph traversal · Enrichment pipeline</div>
  <div class="credit">Built by Sumanta</div>
</div>

<script>
// ── Particle system ──
(function() {
  const c = document.getElementById('particles');
  const colors = ['#06b6d4','#8b5cf6','#10b981','#f59e0b'];
  for (let i = 0; i < 30; i++) {
    const p = document.createElement('div');
    p.className = 'particle';
    const size = Math.random() * 8 + 4;
    p.style.cssText = `width:${size}px;height:${size}px;left:${Math.random()*100}%;animation-duration:${Math.random()*15+10}s;animation-delay:${Math.random()*10}s;background:${colors[Math.floor(Math.random()*colors.length)]}`;
    c.appendChild(p);
  }
})();

// ── JS Logic ──
let pollTimer = null, elapsedTimer = null, startTime = 0, healthRetries = 0, queryType = 'auto', hops = 1, activeSearchId = null;

document.querySelectorAll('.type-btns button').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.type-btns button').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    queryType = btn.dataset.type;
  });
});
document.querySelectorAll('.hop-btns button').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.hop-btns button').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    hops = parseInt(btn.dataset.hops);
  });
});

document.querySelectorAll('.example-chip').forEach(chip => {
  chip.addEventListener('click', () => {
    const q = document.getElementById('query');
    q.value = chip.dataset.q;
    q.focus();
  });
});

function checkHealth() {
  const badge = document.getElementById('health-badge');
  const ctrl = new AbortController();
  const tid = setTimeout(() => ctrl.abort(), 60000);
  fetch('/api/health', {signal: ctrl.signal}).then(r => {
    clearTimeout(tid);
    if (!r.ok) throw new Error();
    return r.json();
  }).then(() => {
    badge.className = 'badge ok';
    badge.textContent = 'Online';
  }).catch(() => {
    clearTimeout(tid);
    healthRetries++;
    if (healthRetries < 12) {
      badge.className = 'badge waking';
      badge.textContent = 'Waking...';
      setTimeout(checkHealth, 5000);
    } else {
      badge.className = 'badge';
      badge.textContent = 'Offline';
    }
  });
}
checkHealth();

function showError(msg) { const e = document.getElementById('error-msg'); e.textContent = msg; e.style.display = 'block'; }
function hideError() { document.getElementById('error-msg').style.display = 'none'; }

document.getElementById('query').addEventListener('keydown', e => { if (e.key === 'Enter') startSearch(); });

async function startSearch(retries) {
  retries = retries || 0;
  if (pollTimer) return;  // guard: a search is already running
  const query = document.getElementById('query').value.trim();
  if (!query) { document.getElementById('query').focus(); return; }
  hideError();
  const btn = document.getElementById('search-btn');
  btn.disabled = true; btn.textContent = 'Starting...';
  try {
    const ctrl = new AbortController();
    const tid = setTimeout(() => ctrl.abort(), 180000);
    const res = await fetch('/api/search', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({query, query_type: queryType, hops: hops}),
      signal: ctrl.signal
    });
    clearTimeout(tid);
    if (!res.ok) throw new Error(await res.text() || 'HTTP ' + res.status);
    const data = await res.json();
    startTime = Date.now();
    document.getElementById('progress-section').style.display = 'block';
    document.getElementById('results-section').style.display = 'none';
    document.getElementById('idle-section').style.display = 'none';
    document.getElementById('exports-grid').innerHTML = '';
    document.getElementById('log-box').textContent = '';
    updateUI(data);
    elapsedTimer = setInterval(() => {
      document.getElementById('elapsed').textContent = ((Date.now() - startTime) / 1000).toFixed(1) + 's';
    }, 200);
    activeSearchId = data.search_id;
    pollTimer = setInterval(() => pollSearch(data.search_id), 1500);
  } catch (err) {
    console.error('Search error:', err);
    if (err.name === 'AbortError' && retries < 3) {
      const waitTime = [8000, 10000, 12000][retries];
      showError('Server cold start — retrying in ' + (waitTime/1000) + 's... (attempt ' + (retries+1) + '/3)');
      setTimeout(() => startSearch(retries + 1), waitTime);
      return;
    }
    showError(err.name === 'AbortError'
      ? 'Service is warming up (cold start). Please wait 60s and try again.'
      : 'Search failed: ' + err.message);
    btn.disabled = false; btn.textContent = 'Run Search';
  }
}

let pollInFlight = false;
async function pollSearch(id) {
  // One poll at a time. Overlapping polls let a late "running" answer overwrite
  // the finished state after the timer had stopped, so the page stuck on Running.
  if (pollInFlight) return;
  pollInFlight = true;
  try {
    const ctrl = new AbortController();
    const tid = setTimeout(() => ctrl.abort(), 15000);
    const res = await fetch('/api/search/' + id, {signal: ctrl.signal});
    clearTimeout(tid);
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const data = await res.json();
    // A newer search started or polling stopped while this answer waited:
    // the answer belongs to an older search and must not touch the screen.
    if (id !== activeSearchId) return;
    updateUI(data);
    if (data.status === 'completed' || data.status === 'failed') {
      clearInterval(pollTimer); clearInterval(elapsedTimer);
      pollTimer = null; elapsedTimer = null;
      activeSearchId = null;
      document.getElementById('search-btn').disabled = false;
      document.getElementById('search-btn').textContent = 'Run Search';
      if (data.status === 'completed') {
        showResults(data);  // handles empty file lists gracefully
      }
      if (data.status === 'failed') showError(data.error || 'Search failed.');
    }
  } catch (e) {
    if (e.name !== 'AbortError') console.warn('Poll error:', e);
  } finally {
    pollInFlight = false;
  }
}

function updateUI(data) {
  const pill = document.getElementById('status-pill');
  const m = { queued: ['Queued', 'status-queued'], running: ['Running', 'status-running'], completed: ['Done', 'status-completed'], failed: ['Failed', 'status-failed'] };
  const [l, c] = m[data.status] || ['—', ''];
  pill.textContent = l; pill.className = 'status-pill ' + c;
  document.getElementById('progress-text').textContent = data.progress || '';
  if (Array.isArray(data.log) && data.log.length > 0) {
    const box = document.getElementById('log-box');
    const nl = String.fromCharCode(10);
    box.textContent = data.log.join(nl);
    box.scrollTop = box.scrollHeight;
  }
}

function showResults(data) {
  document.getElementById('idle-section').style.display = 'none';
  document.getElementById('progress-section').style.display = 'none';
  document.getElementById('results-section').style.display = 'block';
  const g = document.getElementById('exports-grid');
  g.innerHTML = '';
  if (!data.export_files || data.export_files.length === 0) {
    g.innerHTML = '<div class="exports-empty">No export files were generated this run. They may still be processing or were cleaned up to free space. Start a new search to try again.</div>';
    return;
  }
  for (const f of data.export_files) {
    const d = document.createElement('div');
    d.className = 'export-card';
    const u = '/api/exports/' + encodeURIComponent(f.name) + '?search_id=' + data.search_id;
    d.innerHTML = '<div class="name">' + f.name + '</div><div class="size">' + f.size_display + '</div><a href="' + u + '" target="_blank">Download →</a>';
    g.appendChild(d);
  }
}

// --- Session restore: resume active search or show latest results after refresh ---
async function restoreSession() {
  try {
    const list = await (await fetch('/api/searches?limit=10')).json();
    if (!Array.isArray(list) || list.length === 0) return;
    const active = list.find(s => s.status === 'queued' || s.status === 'running');
    const done = !active && list.find(s => s.status === 'completed');
    if (!active && !done) return;
    const data = await (await fetch('/api/search/' + (active ? active.search_id : done.search_id))).json();
    if (data.query) document.getElementById('query').value = data.query;
    if (active) {
      startTime = new Date(data.created_at).getTime() || Date.now();
      document.getElementById('progress-section').style.display = 'block';
      document.getElementById('idle-section').style.display = 'none';
      document.getElementById('results-section').style.display = 'none';
      updateUI(data);
      document.getElementById('search-btn').disabled = true;
      document.getElementById('search-btn').textContent = 'Running...';
      elapsedTimer = setInterval(() => {
        document.getElementById('elapsed').textContent = ((Date.now() - startTime) / 1000).toFixed(1) + 's';
      }, 200);
      activeSearchId = active.search_id;
      pollTimer = setInterval(() => pollSearch(active.search_id), 1500);
    } else if (data.export_files && data.export_files.length > 0) {
      showResults(data);
    }
  } catch (e) { console.warn('Session restore skipped:', e); }
}
restoreSession();
</script>
</body>
</html>
"""


# ── MIME helpers ─────────────────────────────────────────────────────────────

def _guess_mime(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    return {
        ".csv": "text/csv",
        ".json": "application/json",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".graphml": "application/xml",
        ".cyjs": "application/json",
        ".ttl": "text/turtle",
        ".cypher": "text/plain",
        ".parquet": "application/octet-stream",
        ".png": "image/png",
        ".txt": "text/plain",
        ".md": "text/markdown",
    }.get(ext, "application/octet-stream")


# ── Startup ──────────────────────────────────────────────────────────────────


# ── Storage Management ───────────────────────────────────────────────────────

# Retention and the exports disk cap are both env-overridable so a deployment
# can tune them without a code change. The defaults are 24 hours and 1GB.
MAX_STORAGE_MB = int(os.environ.get("MAX_STORAGE_MB", "1024"))
MAX_LOG_LINES_COMPLETED = 100  # Keep only last 100 log lines for completed searches
EXPORT_MAX_AGE_MINUTES = int(os.environ.get("EXPORT_MAX_AGE_MINUTES", "1440"))  # 24 hours
CLEANUP_INTERVAL_SECONDS = 1800  # Run cleanup every 30 minutes

def _enrich_command(export_dir: str) -> list:
    """The argv for the enrichment subprocess.

    Downloading a structure image per compound is the peak-memory step of a
    search. On a 512MB container that is what gets the process OOM-killed
    mid-run, so SEARCH_ENRICH_IMAGES=0 drops the thumbnails while keeping the
    enriched multi-sheet workbook. Built here rather than inline so the switch
    is covered by a test instead of being trusted on faith.
    """
    cmd = [
        sys.executable,
        str(ENGINE_DIR / "enrich_exports.py"),
        "--export-dir", export_dir,
    ]
    if not ENRICH_IMAGES:
        cmd.append("--skip-images")
    return cmd


def _discard_failed_export(export_dir: str) -> None:
    """Delete a failed search's export directory immediately.

    A run that died part-way leaves partial files behind, and on a small
    container that disk is scarce — holding them for the full retention window
    costs space a working search needs. A search that completed keeps its files
    until the normal expiry; a search that failed is dropped straight away.
    """
    if not export_dir:
        return
    try:
        shutil.rmtree(export_dir, ignore_errors=True)
        LOG.info("Removed failed export dir %s", export_dir)
    except Exception as exc:
        LOG.warning("Failed export cleanup deferred (%s)", type(exc).__name__)


def _evict(directory):
    with _storage_lock:
        if _in_use(directory):
            return False
        shutil.rmtree(directory)
        return True


def _cleanup_old_exports():
    """Delete export directories older than EXPORT_MAX_AGE_MINUTES."""
    import shutil
    cutoff = time.time() - (EXPORT_MAX_AGE_MINUTES * 60)
    cleaned = 0
    for export_dir in EXPORTS_DIR.iterdir():
        if export_dir.is_dir() and export_dir.stat().st_mtime < cutoff:
            try:
                cleaned += int(_evict(export_dir))
            except OSError as e:
                LOG.warning("Export cleanup deferred (%s)", type(e).__name__)
    for ws_dir in WORKSPACE_DIR.iterdir():
        if ws_dir.is_dir() and ws_dir.stat().st_mtime < cutoff:
            try:
                cleaned += int(_evict(ws_dir))
            except OSError as e:
                LOG.warning("Could not remove workspace dir %s: %s", ws_dir.name, e)
    if cleaned:
        LOG.info("Cleaned %d old export/workspace directories", cleaned)

_storage_full = False


def _enforce_storage_limit():
    """Delete oldest exports if total storage exceeds MAX_STORAGE_MB."""
    global _storage_full
    max_bytes = MAX_STORAGE_MB * 1024 * 1024
    total = sum(f.stat().st_size for f in EXPORTS_DIR.rglob("*") if f.is_file())
    if total <= max_bytes:
        _storage_full = False
        return
    dirs = sorted(EXPORTS_DIR.iterdir(), key=lambda d: d.stat().st_mtime)
    for d in dirs:
        if total <= max_bytes * 0.8:
            break
        if d.is_dir():
            size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
            try:
                if _evict(d):
                    total -= size
            except OSError as e:
                LOG.warning("Storage enforcement deferred (%s)", type(e).__name__)
    _storage_full = total > max_bytes
    LOG.info("Storage enforced: %.1fMB used (limit: %sMB)", total / 1024 / 1024, MAX_STORAGE_MB)

def _truncate_completed_logs():
    """Truncate logs for completed/failed searches to save SQLite space."""
    try:
        with closing(sqlite3.connect(str(SEARCH_DB), timeout=10)) as conn, conn:
            import evidence
            for sid, raw in conn.execute("SELECT search_id,log FROM searches WHERE status IN ('completed','failed') AND length(log)>10000"):
                warnings = evidence.coverage({"log": _load_json_column(raw, [], text_as_list=True)})
                compact = ["[Log truncated for storage optimization]"] + ["[Source] "+s for s in warnings]
                conn.execute("UPDATE searches SET log=? WHERE search_id=?", (_json.dumps(compact),sid))
            conn.execute("""
                DELETE FROM searches
                WHERE created_at < datetime('now', '-30 days')
            """)
    except Exception as e:
        LOG.warning("Log truncation skipped: %s", e)

def _run_storage_cleanup():
    """Run all storage cleanup tasks."""
    try:
        _cleanup_old_exports()
        _enforce_storage_limit()
        _truncate_completed_logs()
    except Exception as e:
        LOG.warning("Storage cleanup failed (%s)", type(e).__name__)

@app.on_event("startup")
async def startup():
    LOG.info("SciGraph API v3.2.2 starting")
    LOG.info("   Engine dir: %s", ENGINE_DIR)
    LOG.info("   Exports dir: %s", EXPORTS_DIR)
    LOG.info("   Workspace dir: %s", WORKSPACE_DIR)
    LOG.info("   Storage limit: %sMB | Export retention: %.1f h", MAX_STORAGE_MB,
             EXPORT_MAX_AGE_MINUTES / 60)
    LOG.info("   Search watchdog: idle %.0f min | time limit %s", STALL_TIMEOUT / 60,
             f"{MAX_SEARCH_SECONDS / 60:g} min" if MAX_SEARCH_SECONDS > 0 else "none")

    # Accounts store: say out loud which backend is in use, and shout if it is
    # ephemeral (accounts silently disappear on every redeploy otherwise).
    # Warming the connection happens in a background thread with a hard timeout:
    # startup must never block on the database, or the container looks dead and
    # gets killed before it can serve a single request.
    def _warm_accounts():
        try:
            import billing_store as _billing_store
            info = _billing_store.storage_info()
            LOG.info("   Accounts store: %s", info["driver"])
            if info["ephemeral"]:
                LOG.warning(
                    "   ⚠ ACCOUNTS ARE ON EPHEMERAL STORAGE — every deploy or container "
                    "recycle deletes every account, plan and payment record. Set DATABASE_URL "
                    "(Postgres/Neon) or point BILLING_DB at a persistent disk.",
                )
            ready = _billing_store.ensure_schema()
            if ready:
                LOG.info("   Accounts store ready")
                _billing_store.reconcile_searches(SEARCH_DB)
            else:
                LOG.warning("   Accounts store NOT reachable — accounts will retry later, "
                            "searches keep working")
        except Exception as exc:
            LOG.warning("   Accounts store warm-up skipped: %s", exc.__class__.__name__)

    import threading as _threading
    _threading.Thread(target=_warm_accounts, daemon=True).start()
    _run_storage_cleanup()
    # Schedule recurring cleanup every 30 minutes (cancelled on shutdown)
    async def _periodic_cleanup():
        while not _shutdown.is_set():
            try:
                await asyncio.wait_for(_shutdown.wait(), timeout=CLEANUP_INTERVAL_SECONDS)
            except asyncio.TimeoutError:
                await asyncio.to_thread(_run_storage_cleanup)
                if billing_store:
                    try:
                        await asyncio.to_thread(billing_store.reconcile_searches, SEARCH_DB)
                    except Exception:
                        LOG.warning("Settlement recovery deferred")
    asyncio.ensure_future(_periodic_cleanup())

@app.on_event("shutdown")
async def shutdown():
    _shutdown.set()
    LOG.info("SciGraph API shutting down")
