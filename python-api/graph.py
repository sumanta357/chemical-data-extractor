"""Shared network graph payload for the chart and API.

One reader serves the FastAPI endpoint and the local Next.js fallback, so the
canvas, filters and counts cannot drift apart.
"""
import csv
import re
import sys
from functools import lru_cache
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from measurement_score import _pchembl_value, activity_label, assay_family  # noqa: E402

NODE_LIMIT = 450
EDGE_LIMIT = 1200

# Colours for the network view, keyed by entity type in upper case.
GRAPH_TYPE_COLORS = {
    "COMPOUND": "#3b82f6", "LIGAND": "#3b82f6",     # Blue
    "PROTEIN": "#ef4444", "TARGET": "#ef4444",       # Red
    "STRUCTURE": "#22c55e", "PDB": "#22c55e",         # Green
    "ENZYME": "#f97316",                               # Orange
    "GENE": "#a855f7",                                 # Purple
    "PATHWAY": "#eab308",                              # Yellow
    "PATENT": "#f59e0b",                              # Amber
    "PUBLICATION": "#06b6d4",                          # Cyan
    "DISEASE": "#ec4899",                              # Pink
    "TOXICITY": "#14b8a6",                            # Teal
    "ONTOLOGYTERM": "#f43f5e",                        # Rose
    "REACTION": "#0ea5e9",                            # Sky
    "DRUG": "#8b5cf6",                                # Violet
    "ORGANISM": "#84cc16",                           # Lime
}


def build(export_dir, node_limit=NODE_LIMIT, edge_limit=EDGE_LIMIT):
    """Read nodes.csv and edges.csv and return the capped Cytoscape payload."""
    folder = Path(export_dir)
    nodes_file = folder / "nodes.csv"
    edges_file = folder / "edges.csv"
    if not nodes_file.is_file() or not edges_file.is_file():
        raise FileNotFoundError("Graph files not available")

    nodes = []
    kept = set()
    node_total = 0
    with nodes_file.open("r", encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            uid = (row.get("uid:ID") or "").strip()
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

    edges = []
    edge_total = 0
    with edges_file.open("r", encoding="utf-8-sig", newline="") as stream:
        for index, row in enumerate(csv.DictReader(stream), 1):
            source = (row.get(":START_ID") or "").strip()
            target = (row.get(":END_ID") or "").strip()
            if not source or not target:
                continue
            edge_total += 1
            # An edge to a node outside the window would draw a line to nowhere.
            if source not in kept or target not in kept:
                continue
            if len(edges) >= edge_limit:
                continue
            relation = row.get(":TYPE") or "interacts"
            activity = (row.get("activity_type") or "").strip()
            value = activity_label(row)
            score = _pchembl_value(row)
            units = (row.get("units") or "").strip()
            edge_label = f"{activity} {value} {units}".strip() if value else relation
            edges.append({
                "data": {
                    "source": source,
                    "target": target,
                    "label": edge_label[:48],
                    "relation": relation,
                    "record": index,
                    "family": assay_family(row) if (row.get("assay_type") or row.get("assay_format")) else "",
                    "pchembl": str(score) if score is not None else None,
                }
            })

    return {
        "nodes": nodes,
        "edges": edges,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "node_total": node_total,
        "edge_total": edge_total,
        "truncated": len(nodes) < node_total or len(edges) < edge_total,
    }


@lru_cache(maxsize=12)
def cached(export_dir, nodes_mtime, edges_mtime):
    """Cache one payload until either source file changes."""
    return build(export_dir)
