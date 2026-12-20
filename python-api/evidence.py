"""Source-preserving assay evidence and private snapshots, independent of full exports."""
import hashlib
import io
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException, Response
from openpyxl import Workbook

from discovery import records

FACTORS = {"M":9,"mM":6,"µM":3,"μM":3,"uM":3,"nM":0,"pM":-3}


def measurement(edge, nodes, index):
    a, b = edge[":START_ID"], edge[":END_ID"]
    if b.startswith("COMPOUND:"):
        a, b = b, a
    def identity(uid):
        node = nodes.get(uid,{})
        return " · ".join(filter(None,[node.get("name"),uid,node.get("smiles")]))
    def clean(key):
        v = edge.get(key)
        return "" if v in (None, "None", "null") else v
    raw = any(clean("raw_"+key) for key in ("value","text_value","type","units","relation"))
    endpoint, value, qualifier, unit = map(clean, ("raw_type","raw_value","raw_relation","raw_units")
        if raw else ("activity_type","activity_value","standard_relation","units"))
    # A bound can be embedded in a BindingDB value. Keep the untouched
    # activity_value in Standard value and expose the bound in its own field.
    if not raw and not qualifier and clean("source").startswith("BindingDB"):
        import re
        bound = re.fullmatch(r"\s*(<=|>=|<|>|=|≤|≥|~)\s*(.+)", value)
        if bound:
            qualifier, value = bound.groups()
    fmt, kind = clean("assay_format"), clean("assay_type")
    category = ("Cell-based" if "cell-based" in fmt.lower() or "cell based" in fmt.lower()
                else {"B":"Binding","F":"Functional"}.get(kind,"Unclassified"))
    organism = clean("organism") or nodes.get(b,{}).get("organism","")
    assay = clean("assay_id")
    caution = []
    if not all([assay,organism,endpoint,kind,fmt,a,b]) or category=="Unclassified":
        caution.append("Incomplete metadata")
    if qualifier != "=":
        caution.append("Qualified result" if qualifier else "Missing qualifier")
    nm = ""
    try:
        n = Decimal(value)
        if not n.is_finite() or n<=0 or abs(n.adjusted())>100 or len(value)>28:
            raise InvalidOperation
        if unit in FACTORS and endpoint.lower() in ("ic50","ec50","ki","kd","gi50","ac50"):
            nm = format(n.scaleb(FACTORS[unit]),"f")
        else:
            caution.append("No compatible conversion")
    except InvalidOperation:
        caution.append("Missing or non-positive numeric value")
    source = "ChEMBL activity "+clean("activity_id") if clean("activity_id") else assay
    return {"Compound":identity(a),"Target":identity(b),"Organism":organism,
            "Class":category,"Assay":assay,"Endpoint":endpoint,"Value":value or clean("raw_text_value"),
            "Qualifier":qualifier,"Unit":unit,"nM":nm,"Caution":" · ".join(caution),
            "Source":source or (clean("source")+" · " if clean("source") else "")+"edges.csv record "+str(index),"Citation":clean("document"),
            "Assay organism":clean("assay_organism"),"Assay type":kind,"Format":fmt,
            "Basis":"Reported" if raw else "Standardized or legacy fields only",
            "Edge record":str(index),"Text value":clean("raw_text_value"),
            "Standard endpoint":clean("activity_type"),"Standard value":clean("activity_value"),
            "Standard unit":clean("units"),"Standard relation":clean("standard_relation")}


def coverage(state):
    lines = state.get("log") or []
    if not isinstance(lines, list):
        return []
    result = []
    for line in lines:
        if not isinstance(line,str):
            continue
        if line.strip().startswith("[Source] "):
            result.append(line.strip()[9:150])
        if "[ChEMBL]" in line:
            message = line.split("[ChEMBL]",1)[1].strip()
            if any(x in message for x in ("Partial coverage","Target lookup unavailable","zero targets")):
                result.append("ChEMBL · "+message[:150])
    # Routing may skip more than 60 connectors before any queried one finishes.
    # Keep every distinct outcome, including late errors, through log compaction.
    return sorted(dict.fromkeys(result), key=lambda item: item.endswith("| not queried"))


def read(folder, run, state):
    nodes = {r["uid:ID"]:r for r in records(folder,"nodes.csv")}
    rows = []
    excluded = 0
    count = 0
    for count, edge in enumerate(records(folder,"edges.csv"),1):
        if any(edge.get(k) for k in ("activity_type","activity_value","assay_id","raw_value")):
            # Keep narrative annotations and non-target links in the source graph only.
            endpoints = (edge[":START_ID"],edge[":END_ID"])
            if not (any(uid.startswith("COMPOUND:") for uid in endpoints) and
                    any(uid.startswith(("TARGET:", "PROTEIN:", "GENE:")) for uid in endpoints)):
                excluded += 1
                continue
            row = measurement(edge,nodes,count)
            try:
                numeric = Decimal(row["Value"]).is_finite()
            except InvalidOperation:
                numeric = False
            if not numeric:
                excluded += 1
                continue
            rows.append(row)
    receipt = {k:state.get(k) for k in ("query","query_type","hops","created_at","elapsed_seconds")}
    receipt.update(excluded_annotations=excluded,nodes=len(nodes),edges=count,measurements=len(rows),
                   observed_utc=datetime.now(timezone.utc).isoformat(),
                   scope="Hashes identify local files only. Live queries can change.")
    for name in ("nodes.csv","edges.csv","enriched_data.xlsx"):
        path = folder/name
        if path.is_file() and not path.is_symlink():
            h = hashlib.sha256()
            with path.open("rb") as f:
                for chunk in iter(lambda:f.read(65536), b""):
                    h.update(chunk)
            receipt["SHA256 "+name] = h.hexdigest()
    fingerprint = hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()
    return dict(run=run,rows=rows,receipt=receipt,fingerprint=fingerprint,
                excluded=excluded,coverage=coverage(state))


def database(path):
    db = sqlite3.connect(path,timeout=5)
    db.execute("""CREATE TABLE IF NOT EXISTS private_evidence(
        owner INTEGER NOT NULL, run TEXT NOT NULL, payload TEXT NOT NULL,
        PRIMARY KEY(owner,run))""")
    return db


def save(path, owner, run, data, selection):
    ids = list(dict.fromkeys(selection.rows))
    if not selection.project.strip() or not ids or min(ids)<0 or max(ids)>=len(data["rows"]):
        raise HTTPException(422,"Select valid measurements and name the project")
    if data["fingerprint"]!=selection.fingerprint:
        raise HTTPException(409,"Run changed. Reload before saving.")
    payload = dict(data,indices=ids,rows=[data["rows"][i] for i in ids],
                   notes=selection.notes,project=selection.project)
    with closing(database(path)) as db, db:
        db.execute("INSERT OR REPLACE INTO private_evidence VALUES(?,?,?)",
                   (owner,run,json.dumps(payload)))
    return {"selected":len(ids)}


def snapshot(path, owner, run):
    with closing(database(path)) as db:
        row = db.execute("SELECT payload FROM private_evidence WHERE owner=? AND run=?",
                         (owner,run)).fetchone()
        return json.loads(row[0]) if row else None


def restore_selection(data, saved):
    """Remap unchanged records after display filtering without rewriting the snapshot."""
    if not saved or saved["fingerprint"] == data["fingerprint"]:
        return saved
    for key in ("SHA256 nodes.csv", "SHA256 edges.csv"):
        if not data["receipt"].get(key) or data["receipt"][key] != saved.get("receipt", {}).get(key):
            return saved
    lookup = {row["Edge record"]: i for i, row in enumerate(data["rows"])}
    ids = [lookup.get(row.get("Edge record")) for row in saved["rows"]]
    if ids and all(i is not None and data["rows"][i] == row for i, row in zip(ids, saved["rows"])):
        return dict(saved, indices=ids, fingerprint=data["fingerprint"])
    return saved


def projects(path, owner):
    with closing(database(path)) as db:
        return [dict(run=k,project=json.loads(v)["project"]) for k,v in
                db.execute("SELECT run,payload FROM private_evidence WHERE owner=?",(owner,))]


COHORT = ("Target", "Organism", "Class", "Assay", "Endpoint", "Format", "Assay organism")


def cohort_preview(rows):
    from collections import Counter
    from rdkit import Chem
    structures = []
    for row in rows:
        parts = row["Compound"].split(" · ")
        mol = Chem.MolFromSmiles(parts[-1]) if len(parts) >= 3 else None
        structures.append(Chem.MolToSmiles(mol, isomericSmiles=True) if mol else "")
    counts = Counter(structures)
    result = []
    for i, row in enumerate(rows):
        reason = []
        if not structures[i]:
            reason.append("missing or invalid structure")
        if not row["nM"]:
            reason.append("incompatible concentration")
        if row["Qualifier"] != "=":
            reason.append("censored or unknown relation")
        if any(not row.get(k) or row[k].lower() in ("unknown","unclassified","—") for k in COHORT[:5]):
            reason.append("incomplete assay context")
        if not row.get("Format"):
            reason.append("missing assay format")
        if not row.get("Citation"):
            reason.append("missing citation")
        result.append(dict(key=[row.get(k,"") for k in COHORT], smiles=structures[i],
                           duplicate=bool(structures[i] and counts[structures[i]]>1),
                           reason=", ".join(reason)))
    return result


def cohort_export(data, ids, fingerprint):
    if data["fingerprint"] != fingerprint:
        raise HTTPException(409,"Run changed. Reload the evidence.")
    ids = list(dict.fromkeys(ids))
    preview = cohort_preview(data["rows"])
    if not ids or min(ids)<0 or max(ids)>=len(preview) or len(ids)>500:
        raise HTTPException(422,"Select 1–500 measurements")
    if any(preview[i]["reason"] or preview[i]["key"]!=preview[ids[0]]["key"] for i in ids):
        raise HTTPException(422,"Choose eligible rows from one assay cohort")
    manifest = [["Edge record","Decision","Reason","Repeated structure","Canonical isomeric SMILES","Source","Citation"]]
    for i,r in enumerate(data["rows"]):
        m = preview[i]
        manifest.append([r["Edge record"], "Included" if i in ids else "Excluded",
                         m["reason"] or ("" if i in ids else "Not selected"),m["duplicate"],m["smiles"],r.get("Source",""),r.get("Citation","")])
    return download(dict(data, rows=[data["rows"][i] for i in ids], manifest=manifest,
                         project="QSAR cohort v1", notes="Exact concentrations only. Repeated structures retained. Verify assay protocol and missing metadata."))


def compound_workbook(rows):
    from openpyxl.cell import WriteOnlyCell
    wb = Workbook(write_only=True)
    sheet = wb.create_sheet("Compound view")
    sheet.freeze_panes = "A2"
    sheet.append(["Compound", "Grade", "Median pChEMBL", "Range", "Measurements", "Targets",
                  "MW (g/mol)", "XLogP3", "TPSA (Å²)", "H-bond donors", "H-bond acceptors",
                  "Rot. bonds", "Lipinski"])

    def literal(value):
        if not isinstance(value, str):
            return value
        if len(value) > 32767:
            raise HTTPException(422, "Value exceeds Excel cell limit")
        cell = WriteOnlyCell(sheet, value=value)
        cell.data_type = "s"
        return cell

    for row in rows:
        lo, hi = row.get("low"), row.get("high")
        props = row.get("physchem") or {}
        values = [row["name"], row["grade"], row["potency_score"],
                  f"{lo:.2f}–{hi:.2f}" if lo is not None and hi is not None else None,
                  row["evidence_count"], row["target_count"], row.get("molecular_weight"),
                  *(props.get(k) for k in ("xlogp","tpsa","hbd","hba","rotatable_bonds","lipinski_violations"))]
        sheet.append([literal(value) for value in values])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="compound-view.xlsx"',
                             "Cache-Control": "private, no-store"})


def download(data):
    wb = Workbook()
    wb.remove(wb.active)
    def sheet(name, rows):
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append([str(v) if v is not None else "" for v in row])
            for cell in ws[ws.max_row]:
                cell.data_type = "s"  # Treat notes, qualifiers and source strings as literal text.
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for column in ws.columns:
            ws.column_dimensions[column[0].column_letter].width = min(55,max(len(c.value) for c in column)+4)
    rows = data["rows"]
    columns = list(rows[0])
    if "manifest" in data:
        sheet("Selection manifest",data["manifest"])
    sheet("Cohort" if "manifest" in data else "Shortlist",[columns]+[[r[k] for k in columns] for r in rows])
    sheet("Citations",[["Source","Citation"]]+[[r["Source"],r["Citation"]] for r in rows])
    sheet("Project",[["Run","Project","Notes"],[data["run"],data.get("project"),data["notes"]]])
    sheet("Receipt",[["Field","Value"],["Selected",len(rows)],*data["receipt"].items()])
    out = io.BytesIO()
    wb.save(out)
    return Response(out.getvalue(),media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Cache-Control":"private, no-store","Content-Disposition":'attachment; filename="shortlist.xlsx"'})
