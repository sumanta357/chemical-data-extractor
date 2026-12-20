"""Shared grading and bound policy for graph, summary and the legacy workbook."""
import math
import re
from typing import Dict, Optional


def qualifier(edge):
    """Return a non-equality qualifier first, even if another field suggests equality."""
    labels = [(edge.get(k) or "").strip() for k in ("standard_relation","raw_relation")]
    for key in ("activity_value","raw_value","raw_text_value"):
        embedded = re.match(r"^\s*(<=|>=|[<>~≤≥≈])",edge.get(key) or "")
        if embedded:
            return embedded[1]
    return next((v for v in labels if v and v!="="), next((v for v in labels if v),""))


def activity_label(edge):
    value = (edge.get("activity_value") or "").strip()
    q = qualifier(edge)
    return f"{q} {value}" if value and q and q!="=" and not value.startswith(q) else value


def _parse_number(value: str) -> Optional[float]:
    value = (value or "").strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


# Affinity measurements the grade may be built from. Other relation attributes
# (a HAS_STRUCTURE "9.1", a confidence score) are not potency and are ignored.
_AFFINITY_KINDS = ("IC50", "KI", "EC50", "POTENCY", "KD", "AC50")

# Concentration unit -> molar factor. Connectors report affinity values in
# their own units (BindingDB and BRENDA in nM, PDBbind sometimes none at all),
# and a raw measurement is not a pChEMBL value until it is converted.
_UNIT_TO_MOLAR = {
    "M": 1.0,
    "MM": 1e-3,
    "UM": 1e-6,
    "NM": 1e-9,
    "PM": 1e-12,
    "FM": 1e-15,
}

# pChEMBL is -log10(molar), so a real value sits roughly in 0–14 (1 M to
# 1e-14 M). Anything outside that window is a raw measurement that leaked into
# the column, not a potency score, and must not drive a grade.
_PCHEMBL_MIN = 0.0
_PCHEMBL_MAX = 14.0


def _valid_pchembl(value: Optional[float]) -> Optional[float]:
    if value is None or not (_PCHEMBL_MIN < value <= _PCHEMBL_MAX):
        return None
    return value


def assay_family(edge):
    """Prefer recorded context over the endpoint heuristic in legacy exports."""
    fmt = (edge.get("assay_format") or "").lower().replace(" ", "-")
    if "cell-based" in fmt:
        return "cell-based"
    code = (edge.get("assay_type") or "").strip().upper()
    if code:
        return {"B":"binding", "F":"functional"}.get(code, "other")
    if edge.get(":TYPE") == "MEASURED_ACTIVITY" or edge.get("activity_id"):
        return "other"
    kind = (edge.get("activity_type") or "").strip().upper().replace(" ", "")
    if kind.startswith("P") and kind[1:] in _AFFINITY_KINDS:
        kind = kind[1:]
    return "binding" if kind in ("KI","KD") else "functional" if kind in _AFFINITY_KINDS else "other"


def _pchembl_value(edge: Dict[str, str]) -> Optional[float]:
    """One affinity edge on the pChEMBL scale, or None if it cannot be placed.

    The recorded `pchembl_value` is preferred. Many connectors never supply it
    (BindingDB and PDBbind report only activity_value + units, ChEMBL sometimes
    omits it), so the fallback converts the measurement: 2.1 nM is pChEMBL 8.68.
    The old fallback used the raw number, which made 19,490,000 nM read as
    "potency 19490000, grade A" and median pChEMBL 4994 — the units were being
    ignored, not the potency. A value with no usable units is skipped rather
    than guessed at.
    """
    if qualifier(edge) not in ("","="):
        return None
    # Older sources omit relation columns entirely. Modern unresolved bounds
    # must not be treated as exact measurements.
    if "standard_relation" in edge and not qualifier(edge) and edge.get("activity_id"):
        return None
    recorded = _valid_pchembl(_parse_number(edge.get("pchembl_value", "")))
    if recorded is not None:
        return recorded

    kind = (edge.get("activity_type") or "").strip().upper().replace(" ", "")
    value = _parse_number(edge.get("activity_value", ""))
    if value is None:
        return None
    # GtoPdb labels the parameter pKi/pIC50 and already stores the log value.
    if kind.startswith("P") and kind[1:] in _AFFINITY_KINDS:
        return _valid_pchembl(value)
    if kind not in _AFFINITY_KINDS:
        return None
    unit = (
        (edge.get("units") or "")
        .strip()
        .replace("µ", "u")
        .replace("μ", "u")
        .upper()
    )
    factor = _UNIT_TO_MOLAR.get(unit)
    if factor is None:
        return None
    molar = value * factor
    if not math.isfinite(molar) or molar <= 0:
        return None
    return _valid_pchembl(round(-math.log10(molar), 2))
