#!/usr/bin/env python3
"""
Billing / accounts persistence for the hosted platform.

Deliberately isolated from the existing search database (SEARCH_DB): this module
owns its own store so search state, history and exports keep working exactly as
before, with zero migration risk.

The store runs on SQLite by default and on PostgreSQL (Neon and friends) when
DATABASE_URL is set — see db.py. Every query is parameterised; there is no string
interpolation of user input.

Tables
------
users            billing account + plan + usage counters, linked to Supabase
subscriptions    activation history (audit trail for refunds / plan changes)
orders           Razorpay orders we created
payments         captured / failed payments (idempotent on payment_id)
usage_events     per-unit usage ledger (searches, analyst messages)
search_owners    search_id -> user_id, so completed jobs can be attributed
webhook_events   processed webhook event ids (idempotent replay protection)

Identity (sign-up, sign-in, password reset, email confirmation) belongs to
Supabase Auth; this store only mirrors the account and owns billing.

Academic customers also carry a profile (institute, academician type, phone)
so the Academic directory can be filtered and sorted without a second store.
"""

import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from db import INTEGRITY_ERROR, db, initialize

LOG = logging.getLogger("scigraph.billing")

BILLING_DB = Path(os.environ.get("BILLING_DB", "/tmp/scigraph_billing.db"))

# Supabase owns the credentials; this placeholder keeps the NOT NULL column
# satisfied. It is not a hash, so nothing can be authenticated against it.
SUPABASE_PASSWORD_PLACEHOLDER = "supabase"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: Optional[datetime] = None) -> str:
    return (dt or _now()).isoformat()


SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    email               TEXT UNIQUE NOT NULL,
    password_hash       TEXT NOT NULL,
    name                TEXT,
    created_at          TEXT NOT NULL,
    last_login_at       TEXT,
    plan                TEXT NOT NULL DEFAULT 'free',
    plan_status         TEXT NOT NULL DEFAULT 'active',
    period_start        TEXT NOT NULL,
    period_end          TEXT NOT NULL,
    searches_used       INTEGER NOT NULL DEFAULT 0,
    analyst_used        INTEGER NOT NULL DEFAULT 0,
    razorpay_customer_id TEXT,
    email_verified_at   TEXT,
    supabase_user_id    TEXT,
    academic_email      TEXT,
    institute_name      TEXT,
    institute_id        TEXT,
    phone               TEXT,
    academician_type    TEXT
);

CREATE TABLE IF NOT EXISTS subscriptions (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id              INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    plan                 TEXT NOT NULL,
    status               TEXT NOT NULL,
    razorpay_payment_id  TEXT,
    amount_paise         INTEGER,
    started_at           TEXT NOT NULL,
    current_period_end   TEXT,
    cancel_at_period_end INTEGER NOT NULL DEFAULT 0,
    created_at           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id     TEXT UNIQUE NOT NULL,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    plan         TEXT NOT NULL,
    amount_paise INTEGER NOT NULL,
    currency     TEXT NOT NULL DEFAULT 'INR',
    status       TEXT NOT NULL DEFAULT 'created',
    receipt      TEXT,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    payment_id   TEXT UNIQUE NOT NULL,
    order_id     TEXT,
    user_id      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    plan         TEXT,
    amount_paise INTEGER,
    currency     TEXT NOT NULL DEFAULT 'INR',
    status       TEXT NOT NULL,
    method       TEXT,
    captured_at  TEXT,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS usage_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,
    units      INTEGER NOT NULL DEFAULT 1,
    ref        TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_usage_user ON usage_events(user_id, kind, created_at);

CREATE TABLE IF NOT EXISTS search_owners (
    search_id  TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    counted    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS refund_events (
    refund_id TEXT PRIMARY KEY,
    payment_id TEXT NOT NULL,
    amount_paise INTEGER NOT NULL,
    currency TEXT NOT NULL,
    received_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_refunds_payment ON refund_events(payment_id);

CREATE TABLE IF NOT EXISTS webhook_events (
    event_id    TEXT PRIMARY KEY,
    event_type  TEXT,
    received_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS academic_verifications (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    academic_email TEXT NOT NULL,
    domain         TEXT,
    eligible       INTEGER NOT NULL DEFAULT 0,
    reason         TEXT,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_academic_verif_user ON academic_verifications(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_academic_verif_email ON academic_verifications(academic_email);

"""

# Indexes are applied *after* the column migration, never with the tables: an
# index on a column that a pre-existing `users` table does not have yet makes
# the whole schema creation fail (Postgres: undefined column). Every filter
# and sort column of the academic directory is indexed so the listing stays a
# plain indexed scan instead of a table sort.
INDEX_DDL = """
CREATE INDEX IF NOT EXISTS idx_users_plan ON users(plan);
CREATE INDEX IF NOT EXISTS idx_users_institute_name ON users(institute_name);
CREATE INDEX IF NOT EXISTS idx_users_institute_id ON users(institute_id);
CREATE INDEX IF NOT EXISTS idx_users_academician_type ON users(academician_type);
CREATE INDEX IF NOT EXISTS idx_users_academic_email ON users(academic_email);
CREATE INDEX IF NOT EXISTS idx_users_phone ON users(phone);
CREATE INDEX IF NOT EXISTS idx_users_supabase ON users(supabase_user_id);
CREATE INDEX IF NOT EXISTS idx_search_owners_user ON search_owners(user_id, counted);
CREATE INDEX IF NOT EXISTS idx_single_balance ON subscriptions(user_id, plan, status);
CREATE UNIQUE INDEX IF NOT EXISTS idx_single_reservation ON subscriptions(reserved_search);
"""

# Identical shape; Postgres needs a sequence-backed identity instead of
# AUTOINCREMENT and has no PRAGMA. BIGSERIAL keeps the integer ids the rest of
# the code already expects.
POSTGRES_SCHEMA = SQLITE_SCHEMA.replace("INTEGER PRIMARY KEY AUTOINCREMENT",
                                         "BIGSERIAL PRIMARY KEY")
POSTGRES_INDEX_DDL = INDEX_DDL

# Academic profile: added after the first release, so on a database that
# already has a `users` table these are applied as idempotent ALTERs.
PROFILE_COLUMNS = {
    "single_ai_balance": "INTEGER NOT NULL DEFAULT 0",
    "email_verified_at": "TEXT",
    "supabase_user_id": "TEXT",
    "academic_email": "TEXT",
    "institute_name": "TEXT",
    "institute_id": "TEXT",
    "phone": "TEXT",
    "academician_type": "TEXT",
    # Academic plan eligibility: set only by the verification endpoint, reset
    # whenever the academic address on the profile changes.
    "academic_status": "TEXT",
    "academic_verified_at": "TEXT",
    "academic_verified_email": "TEXT",
    "academic_attempts": "INTEGER",
    "academic_last_attempt_at": "TEXT",
}

# The academician categories the Academic plan is sold against.
ACADEMICIAN_TYPES = [
    "Professor",
    "Associate Professor",
    "Assistant Professor",
    "Research Scientist",
    "Research Scholar",
    "PhD Scholar",
    "Postdoctoral Researcher",
    "Lecturer",
    "Other",
]

# Columns the Academic directory may be filtered or sorted on. Whitelisted so
# a sort key can never reach SQL as free text.
DIRECTORY_FILTERS = ("academic_email", "institute_name", "institute_id",
                     "phone", "academician_type")
DIRECTORY_SORTS = DIRECTORY_FILTERS + ("email", "name", "created_at", "searches_used")


def init_db(database=None) -> None:
    """Create the schema.

    Deliberately NOT called at import time: connecting during module import
    would block container startup whenever the database is unreachable, and a
    slow or mistyped DATABASE_URL must never take the site down. The adapter
    creates the tables lazily on first use and retries after a failure.
    """
    if database is None:
        database = db
    database.register_schema(SQLITE_SCHEMA, POSTGRES_SCHEMA)
    database.register_indexes(INDEX_DDL, POSTGRES_INDEX_DDL)
    database.register_columns("users", PROFILE_COLUMNS)
    database.register_columns("subscriptions", {"reserved_search": "TEXT", "single_ai_units": "INTEGER"})


def ensure_schema() -> bool:
    """Best-effort warm-up used by the startup hook. Never raises."""
    init_db()
    return initialize()


def storage_info() -> dict:
    from db import DRIVER_NAME, USE_POSTGRES
    return {
        "driver": DRIVER_NAME,
        "location": "managed postgres" if USE_POSTGRES else str(BILLING_DB),
        "ephemeral": (not USE_POSTGRES) and str(BILLING_DB).startswith("/tmp"),
    }


# ── Users ────────────────────────────────────────────────────────────────────

def mark_email_verified(user_id: int) -> None:
    """Record that Supabase confirmed the address for this account."""
    db.execute(
        "UPDATE users SET email_verified_at = COALESCE(email_verified_at, ?) WHERE id = ?",
        (_iso(), user_id),
    )


def get_user_by_email(email: str) -> Optional[dict]:
    return db.query_one("SELECT * FROM users WHERE email = ?", (email.lower(),))


def get_user_by_id(user_id: int) -> Optional[dict]:
    return db.query_one("SELECT * FROM users WHERE id = ?", (user_id,))


def touch_last_login(user_id: int) -> None:
    db.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (_iso(), user_id))


# ── Supabase-linked accounts ─────────────────────────────────────────────────

def get_user_by_supabase_id(sub: str) -> Optional[dict]:
    if not sub:
        return None
    return db.query_one("SELECT * FROM users WHERE supabase_user_id = ?", (sub,))


def create_supabase_user(sub: str, email: str, name: Optional[str] = None,
                         email_verified: bool = False) -> dict:
    """Create the billing account for a Supabase user on first sight.

    There is no password: authentication lives in Supabase, so the column
    keeps a placeholder that is not a valid hash."""
    now = _now()
    user_id = db.execute(
        """INSERT INTO users (email, password_hash, name, created_at, plan,
               plan_status, period_start, period_end, supabase_user_id,
               email_verified_at)
           VALUES (?, ?, ?, ?, 'free', 'active', ?, ?, ?, ?)""",
        (email.lower(), SUPABASE_PASSWORD_PLACEHOLDER, name, _iso(now),
         _iso(now), _iso(now + timedelta(days=30)), sub,
         _iso(now) if email_verified else None),
    )
    return get_user_by_id(user_id)


def link_supabase_account(user_id: int, sub: str,
                          name: Optional[str] = None,
                          email_verified: bool = False) -> dict:
    """Attach a Supabase id to an account that exists without one.

    A row created before Supabase (or created by a request that lost the race)
    has no `supabase_user_id`, so every lookup by id misses and the insert is
    retried — which fails on the unique email index again, for as long as the
    account lives. Writing the id once ends that loop.

    An account already bound to a *different* Supabase identity is left alone
    and returned unchanged ({} here): the address is the only evidence linking
    the two, and re-pointing a bound account would move another user's plan,
    quota and orders. The caller keeps serving the account it found.
    """
    owner = get_user_by_id(user_id) or {}
    linked = (owner.get("supabase_user_id") or "").strip()
    if linked and linked != sub:
        LOG.info("Account %s is already bound to another Supabase identity; "
                 "leaving it untouched", user_id)
        return {}
    sets = ["supabase_user_id = ?"]
    params = [sub]
    if name:
        sets.append("name = ?")
        params.append(name)
    if email_verified:
        sets.append("email_verified_at = COALESCE(email_verified_at, ?)")
        params.append(_iso())
    params.append(user_id)
    db.execute(f"UPDATE users SET {', '.join(sets)} WHERE id = ?", tuple(params))
    return get_user_by_id(user_id) or {}


def update_identity(user_id: int, changes: dict) -> None:
    """Mirror the details Supabase owns (name, email)."""
    allowed = ("name", "email")
    updates = {k: v for k, v in changes.items() if k in allowed}
    if not updates:
        return
    assignments = ", ".join(f"{column} = ?" for column in updates)
    db.execute(f"UPDATE users SET {assignments} WHERE id = ?",
               tuple(updates.values()) + (user_id,))


# ── Academic profile ─────────────────────────────────────────────────────────

def get_profile(user_id: int) -> dict:
    user = get_user_by_id(user_id) or {}
    return {
        "email": user.get("email"),
        "name": user.get("name"),
        "academic_email": user.get("academic_email"),
        "institute_name": user.get("institute_name"),
        "institute_id": user.get("institute_id"),
        "phone": user.get("phone"),
        "academician_type": user.get("academician_type"),
        "academic_status": user.get("academic_status") or "none",
        "academic_verified_at": user.get("academic_verified_at"),
        "academic_verified_email": user.get("academic_verified_email"),
        "plan": user.get("plan", "free"),
        "email_verified": bool(user.get("email_verified_at")),
    }


def update_profile(user_id: int, fields: dict) -> dict:
    """Write the academic profile. `fields` is already validated by the caller
    and limited to the profile columns, so no key reaches SQL from a request."""
    allowed = ("name", "academic_email", "institute_name", "institute_id",
               "phone", "academician_type")
    updates = {k: v for k, v in fields.items() if k in allowed}
    if updates:
        assignments = ", ".join(f"{column} = ?" for column in updates)
        db.execute(
            f"UPDATE users SET {assignments} WHERE id = ?",
            tuple(updates.values()) + (user_id,),
        )
        # Changing the academic address invalidates any verification that was
        # granted for the previous one. Without this, a verified user could keep
        # their Academic plan while pointing the profile at a new address, and
        # a fresh sign-up could carry over a stale 'verified' status.
        if "academic_email" in updates:
            current = get_user_by_id(user_id) or {}
            if (current.get("academic_verified_email") or "").strip().lower() != \
                    str(updates["academic_email"]).strip().lower():
                clear_academic_verification(user_id)
    return get_profile(user_id)


# ── Academic verification ────────────────────────────────────────────────────

def set_academic_status(user_id: int, status: str, verified_email: Optional[str] = None) -> dict:
    """Set the verification state. `verified` stamps the address and time;
    anything else clears both so a stale address can never be acted on."""
    now = _iso()
    if status == "verified":
        db.execute(
            """UPDATE users SET academic_status = ?, academic_verified_at = ?,
                   academic_verified_email = ?, academic_attempts = academic_attempts + 1,
                   academic_last_attempt_at = ?
                WHERE id = ?""",
            ("verified", now, verified_email, now, user_id),
        )
    else:
        db.execute(
            """UPDATE users SET academic_status = ?, academic_verified_at = NULL,
                   academic_verified_email = NULL, academic_last_attempt_at = ?
                WHERE id = ?""",
            (status, now, user_id),
        )
    return get_user_by_id(user_id) or {}


def clear_academic_verification(user_id: int) -> None:
    set_academic_status(user_id, "pending")


def count_academic_attempts_since(user_id: int, since_iso: str) -> int:
    """Attempts in the window, used to rate-limit verification requests."""
    row = db.query_one(
        """SELECT COUNT(*) AS n FROM academic_verifications
            WHERE user_id = ? AND created_at >= ?""",
        (user_id, since_iso),
    )
    return int(row["n"]) if row else 0


def record_academic_attempt(user_id: int, academic_email: str, domain: str,
                            eligible: bool, reason: str) -> None:
    """Audit row for every verification attempt, successful or not."""
    db.execute(
        """INSERT INTO academic_verifications
               (user_id, academic_email, domain, eligible, reason, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (user_id, academic_email, domain, 1 if eligible else 0, reason, _iso()),
    )


def academic_email_claimed_by_other(academic_email: str, user_id: int) -> bool:
    """True when a *different* already-verified account holds this address.
    One institutional address, one Academic subscription."""
    row = db.query_one(
        """SELECT id FROM users
            WHERE academic_verified_email = ? AND academic_status = 'verified'
              AND id != ? LIMIT 1""",
        (academic_email.strip().lower(), user_id),
    )
    return row is not None


# ── Academic directory ───────────────────────────────────────────────────────

def _ilike() -> str:
    """Case-insensitive match: ILIKE on Postgres, LIKE on SQLite."""
    from db import USE_POSTGRES
    return "ILIKE" if USE_POSTGRES else "LIKE"


def list_academic_customers(plan: str = "academic", q: Optional[str] = None,
                            academic_email: Optional[str] = None,
                            institute_name: Optional[str] = None,
                            institute_id: Optional[str] = None,
                            phone: Optional[str] = None,
                            academician_type: Optional[str] = None,
                            verified: Optional[bool] = None,
                            sort: str = "created_at", order: str = "desc",
                            limit: int = 50, offset: int = 0) -> dict:
    """Filter + sort the academic customers. Every filter is a bound
    parameter and the sort column is whitelisted, so this stays a plain
    indexed query on either driver."""
    if sort not in DIRECTORY_SORTS:
        sort = "created_at"
    direction = "ASC" if str(order).lower() == "asc" else "DESC"
    like = _ilike()

    where = []
    params: list = []
    if plan:
        where.append("plan = ?")
        params.append(plan)
    for column, value in (("academic_email", academic_email),
                          ("institute_name", institute_name),
                          ("institute_id", institute_id),
                          ("phone", phone),
                          ("academician_type", academician_type)):
        if value:
            where.append(f"{column} {like} ?")
            params.append(f"%{value}%")
    if q:
        clause = " OR ".join(
            f"{column} {like} ?" for column in
            ("email", "academic_email", "institute_name", "institute_id",
             "phone", "academician_type", "name")
        )
        where.append(f"({clause})")
        params.extend([f"%{q}%"] * 7)
    if verified is not None:
        where.append("email_verified_at IS NOT NULL" if verified
                     else "email_verified_at IS NULL")

    sql_where = f" WHERE {' AND '.join(where)}" if where else ""
    total = db.query_one(f"SELECT COUNT(*) AS n FROM users{sql_where}", tuple(params))
    rows = db.query_all(
        f"""SELECT id, email, name, academic_email, institute_name, institute_id,
                   phone, academician_type, plan, plan_status, searches_used,
                   created_at, last_login_at, email_verified_at
              FROM users{sql_where}
          ORDER BY {sort} {direction}, id {direction}
             LIMIT ? OFFSET ?""",
        tuple(params) + (max(1, min(int(limit), 200)), max(0, int(offset))),
    )
    return {"academics": rows, "total": int(total["n"]) if total else 0,
            "limit": limit, "offset": offset, "sort": sort, "order": direction.lower()}


def _period_end(now: datetime, period_days: int) -> datetime:
    """End of the usage period for a plan.

    `period_days = 0` means the plan does not expire (the Single Search
    plan). The period is pinned a century ahead rather than left open: a
    zero-length period would make `reset_period_if_due` roll the counters
    over immediately and hand back the one search that was just bought.
    """
    if period_days and period_days > 0:
        return now + timedelta(days=period_days)
    return now + timedelta(days=36500)


def set_plan(user_id: int, plan: str, period_days: int = 30,
             status: str = "active", payment_id: Optional[str] = None,
             amount_paise: Optional[int] = None) -> dict:
    """Activate/change a plan and (re)start the usage period."""
    now = _now()
    period_end = _period_end(now, period_days)
    db.execute(
        """UPDATE users
              SET plan = ?, plan_status = ?, period_start = ?, period_end = ?,
                  searches_used = 0, analyst_used = 0
            WHERE id = ?""",
        (plan, status, _iso(now), _iso(period_end), user_id),
    )
    record_subscription(user_id, plan, status, payment_id, amount_paise, period_days)
    return get_user_by_id(user_id)


def record_subscription(user_id: int, plan: str, status: str,
                        payment_id: Optional[str] = None,
                        amount_paise: Optional[int] = None,
                        period_days: int = 30) -> None:
    """Audit row for plan changes (used by refunds and failed payments too)."""
    now = _now()
    db.execute(
        """INSERT INTO subscriptions (user_id, plan, status, razorpay_payment_id,
               amount_paise, started_at, current_period_end, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (user_id, plan, status, payment_id, amount_paise,
         _iso(now), _iso(_period_end(now, period_days)), _iso(now)),
    )


# ── Orders & payments ────────────────────────────────────────────────────────

def create_order(order_id: str, user_id: int, plan: str, amount_paise: int,
                 receipt: str, currency: str = "INR") -> None:
    db.execute(
        """INSERT INTO orders (order_id, user_id, plan, amount_paise, currency,
               status, receipt, created_at)
           VALUES (?, ?, ?, ?, ?, 'created', ?, ?)
           ON CONFLICT(order_id) DO NOTHING""",
        (order_id, user_id, plan, amount_paise, currency, receipt, _iso()),
    )


def get_order(order_id: str) -> Optional[dict]:
    return db.query_one("SELECT * FROM orders WHERE order_id = ?", (order_id,))


def latest_unconfirmed_order(user_id: int) -> Optional[dict]:
    """Most recent order we never saw confirmed (used for reconciliation)."""
    return db.query_one(
        """SELECT order_id, plan, amount_paise, created_at FROM orders
            WHERE user_id = ? AND status = 'created'
            ORDER BY created_at DESC LIMIT 1""",
        (user_id,),
    )


def set_order_status(order_id: str, status: str) -> None:
    db.execute("UPDATE orders SET status = ? WHERE order_id = ?", (status, order_id))


def record_payment(payment_id: str, order_id: Optional[str], user_id: Optional[int],
                   plan: Optional[str], amount_paise: Optional[int], status: str,
                   method: Optional[str] = None, captured: bool = False) -> bool:
    """Insert a payment. Returns False when the payment id already exists
    (idempotent replay protection — Razorpay may deliver events more than once)."""
    try:
        db.execute(
            """INSERT INTO payments (payment_id, order_id, user_id, plan, amount_paise,
                   status, method, captured_at, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (payment_id, order_id, user_id, plan, amount_paise, status, method,
             _iso() if captured else None, _iso()),
        )
        return True
    except INTEGRITY_ERROR:
        return False


def get_payment(payment_id: str) -> Optional[dict]:
    return db.query_one("SELECT * FROM payments WHERE payment_id = ?", (payment_id,))


# ── Usage ────────────────────────────────────────────────────────────────────

def record_usage(user_id: int, kind: str, units: int = 1, ref: Optional[str] = None) -> None:
    db.execute(
        "INSERT INTO usage_events (user_id, kind, units, ref, created_at) VALUES (?, ?, ?, ?, ?)",
        (user_id, kind, units, ref, _iso()),
    )


def increment_counters(user_id: int, searches: int = 0, analyst: int = 0) -> None:
    db.execute(
        "UPDATE users SET searches_used = searches_used + ?, analyst_used = analyst_used + ? "
        "WHERE id = ?",
        (searches, analyst, user_id),
    )


def has_paid_access(user):
    return user["plan"] not in ("free", "single")


def _convert_single(sql, user, now):
    """Once per legacy account. Older active rows can be superseded purchases."""
    from billing import PLANS
    uid = user["id"]
    amount = PLANS["single"]["analyst_messages"]
    active = sql("""SELECT id FROM subscriptions WHERE user_id=? AND plan='single'
                    AND status='active' ORDER BY started_at DESC,id DESC LIMIT 1""",(uid,)).fetchone()
    balance = max(0, (user.get("single_ai_balance") or 0) + amount - user["analyst_used"])
    if active:
        spent = user["searches_used"] >= 1
        held = None if spent else sql("""SELECT search_id FROM search_owners WHERE user_id=?
            AND counted=0 AND created_at>=? ORDER BY created_at LIMIT 1""",(uid,user["period_start"])).fetchone()
        sql("""UPDATE subscriptions SET status=?,single_ai_units=?,reserved_search=? WHERE id=?""",
            ("spent" if spent else "credit", min(balance,amount), held["search_id"] if held else None, active["id"]))
    elif not user["searches_used"]:
        # Some imported accounts have the plan record only. Preserve that allowance once.
        sql("""INSERT INTO subscriptions(user_id,plan,status,started_at,created_at,single_ai_units)
               VALUES (?,'single','credit',?,?,?)""",(uid,user["period_start"],_iso(now),min(balance,amount)))
    sql("""UPDATE users SET plan='free',plan_status='active',searches_used=0,analyst_used=0,
           single_ai_balance=?,period_start=?,period_end=? WHERE id=?""",
        (balance,_iso(now),_iso(_period_end(now,PLANS["free"]["period_days"])),uid))
    return dict(sql("SELECT * FROM users WHERE id=?",(uid,)).fetchone())


def _carry_ai(sql, user, refund_id=None):
    """Attribute unused messages by purchase, without taking another order's balance."""
    from billing import PLANS
    balance = user.get("single_ai_balance") or 0
    if not balance:
        return 0
    included = PLANS["free"]["analyst_messages"] if user["plan"]=="free" else 0
    consumed = min(balance, max(0,user["analyst_used"]-included))
    remaining = balance-consumed
    # Use oldest grants first. Any pre-ledger balance is older than the listed grants.
    rows = sql("""SELECT id,single_ai_units FROM subscriptions WHERE user_id=? AND plan='single'
        AND status IN ('credit','spent') AND single_ai_units>0 ORDER BY id DESC""",(user["id"],)).fetchall()
    for row in rows:
        unused = min(remaining,row["single_ai_units"])
        remaining -= unused
        if refund_id is not None:
            if row["id"]==refund_id:
                return balance-unused
        elif unused!=row["single_ai_units"]:
            sql("UPDATE subscriptions SET single_ai_units=? WHERE id=?",(unused,row["id"]))
    return balance if refund_id is not None else balance-consumed


def _issue_singles(sql, user):
    from billing import PLANS
    units = PLANS["single"]["analyst_messages"]
    n = sql("""UPDATE subscriptions SET status='credit',single_ai_units=?
               WHERE user_id=? AND plan='single' AND status='queued'""",(units,user["id"])).rowcount
    if n:
        user["single_ai_balance"] = (user.get("single_ai_balance") or 0) + units*n
        sql("UPDATE users SET single_ai_balance=? WHERE id=?",(user["single_ai_balance"],user["id"]))


def _transition(user_id, purchase=None, refunded=False):
    """Lock the account first, then the order. Preserve overlapping captures in FIFO order."""
    from billing import stored_plan
    with db.billing_transaction() as (sql, lock):
        user = dict(sql("SELECT * FROM users WHERE id=?" + lock, (user_id,)).fetchone())
        now = _now()
        stamp = _iso(now)
        if user["plan"]=="single":
            user = _convert_single(sql,user,now)
        if purchase:
            order, payment = purchase
            oid, pid = order["order_id"], payment["id"]
            locked = dict(sql("SELECT * FROM orders WHERE order_id=? AND user_id=?" + lock,
                              (oid,user_id)).fetchone())
            if any(locked[k] != order[k] for k in ("plan","amount_paise","currency")):
                raise ValueError("Order changed")
            previous = sql("SELECT order_id,status FROM payments WHERE payment_id=?", (pid,)).fetchone()
            if previous and (previous["order_id"] != oid or previous["status"] != "captured"):
                return None
            if locked["status"] == "paid":
                return user if previous else None
            if not previous:
                sql("""INSERT INTO payments(payment_id,order_id,user_id,plan,amount_paise,status,method,captured_at,created_at)
                       VALUES(?,?,?,?,?,'captured',?,?,?)""",
                    (pid,oid,user_id,order["plan"],order["amount_paise"],payment.get("method"),stamp,stamp))
            total = sql("SELECT SUM(amount_paise) AS total FROM refund_events WHERE payment_id=? AND currency='INR'",
                        (pid,)).fetchone()["total"]
            if total and total == order["amount_paise"]:
                sql("UPDATE payments SET status='refunded' WHERE payment_id=?", (pid,))
                sql("UPDATE orders SET status='refunded' WHERE order_id=?", (oid,))
                return None
            sql("UPDATE orders SET status='paid' WHERE order_id=?", (oid,))
            sql("""INSERT INTO subscriptions(user_id,plan,status,razorpay_payment_id,amount_paise,started_at,created_at)
                   VALUES(?,?,'queued',?,?,?,?)""",
                (user_id,order["plan"],pid,order["amount_paise"],stamp,stamp))

        end = datetime.fromisoformat(user["period_end"])
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        expired = now >= end
        if has_paid_access(user) and not expired:
            return user
        pending = sql("""SELECT id,plan FROM subscriptions WHERE user_id=? AND status='queued' AND plan<>'single'
                         ORDER BY id LIMIT 1""", (user_id,)).fetchone()
        if not pending and not expired:
            _issue_singles(sql,user)
            return user
        plan = stored_plan(pending["plan"] if pending else "free")
        if pending and plan["id"] != pending["plan"]:
            raise ValueError("Unknown queued plan")
        if not pending and user["plan"]=="free" and not refunded and user["period_start"] < user["period_end"]:
            # Keep the original 30-day schedule even after a long absence.
            length = timedelta(days=plan["period_days"])
            now = end + ((now-end)//length)*length
            stamp = _iso(now)
        until = _iso(_period_end(now, plan["period_days"]))
        if pending:
            sql("UPDATE subscriptions SET status='active',started_at=?,current_period_end=? WHERE id=?",
                (stamp,until,pending["id"]))
        balance = _carry_ai(sql,user)
        sql("""UPDATE users SET plan=?,plan_status=?,period_start=?,period_end=?,
               searches_used=0,analyst_used=0,single_ai_balance=? WHERE id=?""",
            (plan["id"],"refunded" if refunded and not pending else "active",stamp,until,balance,user_id))
        updated = dict(sql("SELECT * FROM users WHERE id=?", (user_id,)).fetchone())
        if updated["plan"]=="free":
            _issue_singles(sql,updated)
        return updated


def refund_totals(pid):
    return db.query_one("""SELECT COALESCE(SUM(amount_paise),0) AS total FROM refund_events
                           WHERE payment_id=? AND currency='INR'""",(pid,))["total"]


def record_refund(refund):
    """Persist before acknowledging, including events delivered before capture."""
    rid, pid = refund.get("id"), refund.get("payment_id")
    amount = refund.get("amount")
    if not rid or not pid or type(amount) is not int or amount <= 0:
        return False
    db.run("""INSERT INTO refund_events(refund_id,payment_id,amount_paise,currency,received_at)
                  VALUES (?,?,?,?,?) ON CONFLICT(refund_id) DO NOTHING""",
               (rid,pid,amount,refund.get("currency") or "INR",_iso()))
    reconcile_refund(pid)
    return True


def reconcile_refund(pid):
    payment = get_payment(pid)
    if payment and payment["status"]=="captured" and payment["amount_paise"] and refund_totals(pid)==payment["amount_paise"]:
        return refund_capture(payment["user_id"],pid)


def refund_capture(uid, pid):
    """A delayed refund may refer to an older or still queued purchase."""
    with db.billing_transaction() as (sql,lock):
        user = dict(sql("SELECT * FROM users WHERE id=?"+lock,(uid,)).fetchone())
        purchase = sql("SELECT id,status,plan FROM subscriptions WHERE user_id=? AND razorpay_payment_id=? ORDER BY id DESC LIMIT 1",
                       (uid,pid)).fetchone()
        if purchase and purchase["plan"]=="single" and purchase["status"] in ("credit","spent"):
            balance = _carry_ai(sql,user,refund_id=purchase["id"])
            sql("UPDATE subscriptions SET status='refunded',single_ai_units=0 WHERE id=?", (purchase["id"],))
            sql("UPDATE payments SET status='refunded' WHERE payment_id=?", (pid,))
            sql("UPDATE users SET single_ai_balance=? WHERE id=?", (balance,uid))
            user["single_ai_balance"]=balance
            return user
        if not purchase or purchase["status"] not in ("active","queued"):
            return user
        sql("UPDATE subscriptions SET status='refunded' WHERE id=?", (purchase["id"],))
        sql("UPDATE payments SET status='refunded' WHERE payment_id=?", (pid,))
        latest = sql("SELECT id FROM subscriptions WHERE user_id=? AND current_period_end IS NOT NULL ORDER BY started_at DESC,id DESC LIMIT 1",
                     (uid,)).fetchone()
        if (purchase["status"] == "queued" or not latest or latest["id"] != purchase["id"]
                or user["plan"] != purchase["plan"]):
            return user
        stamp = _iso()
        sql("""UPDATE users SET plan='free',plan_status='refunded',period_start=?,period_end=?,
               searches_used=0,analyst_used=0,single_ai_balance=? WHERE id=?""",
            (stamp,stamp,_carry_ai(sql,user),uid))
    return _transition(uid, refunded=True)


def activate_capture(order, payment):
    # The same check after commit covers a refund arriving during capture.
    pid = payment["id"]
    result = _transition(order["user_id"], (order,payment))
    if result:
        return reconcile_refund(pid) or result
    return result


def reset_period_if_due(user):
    if not user:
        return user
    if user["plan"] != "single":
        end = datetime.fromisoformat(user["period_end"])
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        if _now() < end:
            return user
    return _transition(user["id"])


# A refunded hold can finish, but must never block or spend the next paid credit.
BILLABLE_PENDING = """o.counted=0 AND NOT EXISTS (
    SELECT 1 FROM subscriptions s WHERE s.reserved_search=o.search_id AND s.status='refunded'
)"""


class SearchQuotaReached(Exception):
    pass


def set_search_owner(search_id: str, user_id: int) -> None:
    """Lock the account so two simultaneous requests cannot spend the last slot."""
    from billing import stored_plan
    with db.billing_transaction() as (sql,lock):
        user = dict(sql("SELECT * FROM users WHERE id=?"+lock,(user_id,)).fetchone())
        if sql("SELECT 1 FROM search_owners WHERE search_id=?",(search_id,)).fetchone():
            return
        pending = sql(f"""SELECT COUNT(*) AS n FROM search_owners o WHERE o.user_id=?
                      AND {BILLABLE_PENDING} AND o.created_at>=?""",(user_id,user["period_start"])).fetchone()["n"]
        if user["searches_used"]+pending >= stored_plan(user["plan"])["searches"]:
            credit = sql("""SELECT id FROM subscriptions WHERE user_id=? AND plan='single'
                         AND status='credit' AND reserved_search IS NULL ORDER BY id LIMIT 1""",
                         (user_id,)).fetchone() if user["plan"]=="free" else None
            if not credit:
                raise SearchQuotaReached()
            sql("UPDATE subscriptions SET reserved_search=? WHERE id=?",(search_id,credit["id"]))
        sql("INSERT INTO search_owners (search_id,user_id,created_at) VALUES (?,?,?)",
            (search_id,user_id,_iso()))


def get_search_owner(search_id: str) -> Optional[int]:
    """The account that started a search, or None for an anonymous one."""
    row = db.query_one("SELECT user_id FROM search_owners WHERE search_id = ?", (search_id,))
    return int(row["user_id"]) if row else None


def single_credit_counts(user_ids):
    """Include active holds in this period's limit. Pending jobs are subtracted once."""
    if not user_ids:
        return {}
    marks = ",".join("?" for _ in user_ids)
    rows = db.query_all(f"""SELECT s.user_id,COUNT(*) AS n FROM subscriptions s
        JOIN users u ON s.user_id=u.id
        LEFT JOIN search_owners o ON o.search_id=s.reserved_search
        WHERE s.user_id IN ({marks}) AND s.plan='single' AND s.status='credit'
        AND (s.reserved_search IS NULL OR o.created_at>=u.period_start)
        GROUP BY s.user_id""",tuple(user_ids))
    return {row["user_id"]:row["n"] for row in rows}


def _settle_credit(sql, user, owner, search_id, completed):
    """Use the first successful results for Free, even if jobs finish out of order."""
    from billing import PLANS
    uid = user["id"]
    current = owner["created_at"] >= user["period_start"] and user["plan"]=="free"
    held = sql("""SELECT id,status FROM subscriptions WHERE user_id=? AND reserved_search=?""",
               (uid,search_id)).fetchone()
    if held and held["status"]=="refunded":
        sql("UPDATE subscriptions SET reserved_search=NULL WHERE id=?", (held["id"],))
        return False
    if held:
        if completed and (not current or user["searches_used"]>=PLANS["free"]["searches"]):
            sql("UPDATE subscriptions SET status='spent',reserved_search=NULL WHERE id=?", (held["id"],))
        else:
            # If a later paid job finished first, transfer its hold to a pending free job.
            other = None
            if completed:
                other = sql("""SELECT o.search_id FROM search_owners o
                    LEFT JOIN subscriptions s ON s.reserved_search=o.search_id
                    WHERE o.user_id=? AND o.counted=0 AND o.created_at>=? AND s.id IS NULL
                    ORDER BY o.created_at LIMIT 1""",(uid,user["period_start"])).fetchone()
            sql("UPDATE subscriptions SET reserved_search=? WHERE id=?",
                (other["search_id"] if other else None,held["id"]))
    elif current and not completed:
        # An unsuccessful free job opens a slot for an already-running paid job.
        other = sql("""SELECT s.id FROM subscriptions s JOIN search_owners o ON o.search_id=s.reserved_search
            WHERE s.user_id=? AND s.status='credit' AND o.counted=0 AND o.created_at>=?
            ORDER BY o.created_at LIMIT 1""",(uid,user["period_start"])).fetchone()
        if other:
            sql("UPDATE subscriptions SET reserved_search=NULL WHERE id=?", (other["id"],))
    return True


def finalize_search(search_id: str, completed: bool, *, discard=False) -> None:
    """Exactly once under the same account lock as payment, renewal and admission."""
    with db.billing_transaction() as (sql, lock):
        row = sql("SELECT user_id FROM search_owners WHERE search_id=?", (search_id,)).fetchone()
        if not row:
            return
        user = sql("SELECT * FROM users WHERE id=?"+lock,(row["user_id"],)).fetchone()
        owner = sql("SELECT user_id,created_at,counted FROM search_owners WHERE search_id=?"+lock,
                    (search_id,)).fetchone()
        if not owner or owner["counted"] != 0:
            return
        sql("UPDATE search_owners SET counted=? WHERE search_id=?", (1 if completed else -1,search_id))
        charge = _settle_credit(sql,user,owner,search_id,completed)
        if completed:
            if charge:
                sql("UPDATE users SET searches_used=searches_used+1 WHERE id=? AND period_start<=?",
                    (owner["user_id"],owner["created_at"]))
            sql("INSERT INTO usage_events(user_id,kind,units,ref,created_at) VALUES (?,'search',1,?,?)",
                (owner["user_id"],search_id,_iso()))
        elif discard:
            sql("DELETE FROM search_owners WHERE search_id=? AND counted=-1",(search_id,))


def reconcile_searches(search_db):
    """Only settle durable terminal jobs. Missing local history is not evidence of failure."""
    from contextlib import closing
    import sqlite3
    with closing(sqlite3.connect(str(search_db))) as runs:
        for record in db.query_all("SELECT search_id FROM search_owners WHERE counted=0"):
            sid = record["search_id"]
            row = runs.execute("SELECT status,charge_search FROM searches WHERE search_id=?", (sid,)).fetchone()
            if row and row[0]=="failed":
                finalize_search(sid, False)
            elif row and row[0]=="completed" and row[1] is not None:
                # Legacy completions have no durable billable outcome. Require manual review.
                finalize_search(sid, bool(row[1]))


def count_inflight_searches(user_id: int, since_iso: Optional[str] = None) -> int:
    """Searches this user owns that have not been counted yet.

    A search is only added to `searches_used` when it *completes*, so between
    starting a job and it finishing the user could otherwise open an unbounded
    number of parallel searches and never trip the quota. Counting in-flight
    work makes the limit reflect what has actually been started.

    Bounded to the current period so a job left over from a previous cycle (or
    from before a plan upgrade) cannot consume the new allowance.
    """
    statement = f"SELECT COUNT(*) AS n FROM search_owners o WHERE o.user_id=? AND {BILLABLE_PENDING}"
    if since_iso:
        row = db.query_one(statement + " AND o.created_at >= ?", (user_id, since_iso))
    else:
        row = db.query_one(statement, (user_id,))
    return int(row["n"]) if row else 0


def delete_expired_search_owners(days: int = 7) -> None:
    db.execute("DELETE FROM search_owners WHERE created_at < ?",
               (_iso(_now() - timedelta(days=days)),))


# ── Webhook dedupe ───────────────────────────────────────────────────────────

def claim_webhook_event(event_id: str, event_type: Optional[str] = None) -> bool:
    """True the first time an event id is seen; False on replay."""
    try:
        db.run(
            "INSERT INTO webhook_events (event_id, event_type, received_at) VALUES (?, ?, ?)",
            (event_id, event_type, _iso()),
        )
        return True
    except INTEGRITY_ERROR:
        return False


# ── Reporting ────────────────────────────────────────────────────────────────

def recent_payments(user_id: int, limit: int = 20) -> list[dict]:
    return db.query_all(
        """SELECT p.payment_id,p.plan,p.amount_paise,p.status,p.method,p.captured_at,p.created_at,
                    (SELECT s.status FROM subscriptions s WHERE s.user_id=p.user_id AND s.razorpay_payment_id=p.payment_id
                     ORDER BY s.id DESC LIMIT 1) AS access_status,
                    (SELECT SUM(r.amount_paise) FROM refund_events r WHERE r.payment_id=p.payment_id) AS refunded_paise
             FROM payments p WHERE p.user_id = ? ORDER BY p.created_at DESC LIMIT ?""",
        (user_id, limit),
    )


def recent_usage(user_id: int, kind: str = "search", limit: int = 50) -> list[dict]:
    return db.query_all(
        """SELECT ref, created_at FROM usage_events
            WHERE user_id = ? AND kind = ? ORDER BY created_at DESC LIMIT ?""",
        (user_id, kind, limit),
    )


def stats() -> dict:
    users = db.query_one("SELECT COUNT(*) AS c FROM users") or {"c": 0}
    paid = db.query_one("SELECT COUNT(*) AS c FROM users WHERE plan <> 'free'") or {"c": 0}
    payments = db.query_one("SELECT COUNT(*) AS c FROM payments") or {"c": 0}
    return {"users": users["c"], "paying_users": paid["c"], "payments": payments["c"]}


# Register the schema only — no connection is opened at import time.
init_db()