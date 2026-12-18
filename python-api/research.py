"""Small, account-scoped notebook and verifiable run receipts."""
import csv
import hashlib
from collections import Counter
from math import isfinite
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
from fastapi import HTTPException


@contextmanager
def transaction(db):
    with closing(sqlite3.connect(str(db), timeout=10)) as conn, conn:
        yield conn


def migrate(db):
    sql = Path(__file__).with_name("001_annotations.sql").read_text(encoding="utf8")
    with transaction(db) as conn:
        conn.executescript(sql)


def annotate(db, owner, sid, project, note):
    with transaction(db) as conn:
        conn.execute("""INSERT INTO run_annotations(owner, run, project, note)
          VALUES (?,?,?,?) ON CONFLICT(owner,run) DO UPDATE
          SET project=excluded.project, note=excluded.note""",
                     (owner, sid, project.strip(), note.strip()))


def projects(db, owner):
    with transaction(db) as conn:
        return dict(conn.execute("SELECT run,project FROM run_annotations WHERE owner=?", (owner,)))


def annotation(db, owner, sid):
    with transaction(db) as conn:
        row = conn.execute("SELECT project,note FROM run_annotations WHERE owner=? AND run=?",
                           (owner, sid)).fetchone()
    return dict(zip(("project","note"), row or ("","")))


def finite(value):
    try:
        return isfinite(float(value))
    except (TypeError, ValueError):
        return False


def receipt(state, root, *, sample=False):
    directory = Path(state.get("export_dir") or ".").resolve()
    if state.get("status") != "completed" or root.resolve() not in directory.parents:
        raise HTTPException(409, "No completed local graph available")
    files = {}
    labels = {}
    examples = []
    relations = Counter()
    groups = Counter()
    scored = 0
    incomplete = 0
    for name in ("nodes.csv", "edges.csv"):
        file = directory / name
        if not file.is_file() or file.is_symlink():
            raise HTTPException(410, "Graph files expired or unavailable")
        digest = hashlib.sha256()
        with file.open("rb") as stream:
            for block in iter(lambda: stream.read(65536), b""):
                digest.update(block)
        count = 0
        with file.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                count += 1
                if name == "edges.csv":
                    relations[(row.get(":TYPE") or "Unknown").strip()] += 1
                    scored += int(finite(row.get("pchembl_value")))
                    endpoint = (row.get("activity_type") or "").strip()
                    unit = (row.get("units") or "").strip()
                    value = (row.get("activity_value") or "").strip()
                    if value and finite(value) and endpoint and unit:
                        groups[(endpoint, unit)] += 1
                    elif value:
                        incomplete += 1
                if sample and name == "nodes.csv" and count <= 3000:
                    labels[row["uid:ID"]] = (row.get("name") or row["uid:ID"])[:80]
                if sample and name == "edges.csv" and count <= 25:
                    examples.append({
                        key: labels.get(row.get(key), (row.get(key) or "")[:80])
                        if key in (":START_ID",":END_ID") else (row.get(key) or "")[:80]
                        for key in (":START_ID",":END_ID",":TYPE","activity_type","activity_value","units","pchembl_value","assay_id")
                    })
        files[name] = {"rows": count, "sha256": digest.hexdigest()}
    result = {k:state.get(k) for k in ("search_id","created_at","query","query_type","hops","elapsed_seconds")}
    result.update(schema="chem.run/1", files=files,
                  method="Full exported graph, before display filters. Row counts exclude headers.",
                  limitations="Live sources can change. Missing edges are not evidence of absence. Patent links do not establish coverage. Assays may differ in endpoint and conditions.")
    result["coverage"] = {
        "relations": dict(relations.most_common()),
        "pchembl_rows": scored,
        "incomplete_values": incomplete,
        "measurements": [{"endpoint": key[0], "unit": key[1], "rows": n}
                         for key,n in groups.most_common()],
    }
    if sample:
        result["first_25_edges"] = examples
    return result
