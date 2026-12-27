"""Source-preserving assay evidence and private snapshots, independent of full exports."""
import hashlib
import io
import json
import sqlite3
import re
from functools import lru_cache
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException, Response
from openpyxl import Workbook

from discovery import records

FACTORS = {"M":9,"mM":6,"µM":3,"μM":3,"uM":3,"nM":0,"pM":-3}


@lru_cache(maxsize=2048)
def structure(smiles):
    """Parse only the recorded structure. Never search by name or strip a salt."""
    if not smiles:
        return "", "Missing"
    from rdkit import Chem, rdBase
    try:
        with rdBase.BlockLogs():
            params = Chem.SmilesParserParams()
            params.parseName = False
            mol = Chem.MolFromSmiles(smiles, params)
            if mol and mol.GetNumAtoms():
                return Chem.MolToSmiles(mol, isomericSmiles=True), "Valid"
    except (ValueError, RuntimeError):
        pass
    return "", "Invalid"


def molecular_fields(row):
    if "Compound ID" in row:
        return row
    # Legacy snapshots stored label, graph ID and optional structure together.
    # Only split an unambiguous ID token, never consult a newer run.
    result = dict(row)
    for label, pattern in (("Compound",r"COMPOUND:\S+"),("Target",r"(?:TARGET|PROTEIN|GENE):\S+")):
        parts = row.get(label,"").split(" · ")
        matches = [i for i,v in enumerate(parts) if re.fullmatch(pattern,v)]
        i = matches[0] if len(matches)==1 else None
        result[label+" Name"] = " · ".join(parts[:i]) if i is not None else ""
        result[label+" ID"] = parts[i] if i is not None else ""
        if label=="Compound":
            result["SMILES"] = parts[-1] if i is not None and i==len(parts)-2 else ""
    return result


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
    fallback = bool(raw and (not value or not endpoint or not unit) and clean("activity_value")
                    and clean("activity_type") and clean("units"))
    if fallback:
        endpoint,value,qualifier,unit = map(clean,("activity_type","activity_value","standard_relation","units"))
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
    from measurement_score import qualifier as bound_label
    discrepancy = bound_label(edge)
    if fallback:
        caution.append("Incomplete reported fields · standardized value shown")
    if discrepancy and discrepancy!="=" and discrepancy!=qualifier:
        caution.append("Check conflicting qualifiers")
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
    provider = clean("source").strip()
    activity = clean("activity_id")
    if activity:
        source = f"{provider or 'Unknown provider'} activity {activity}"
    elif assay:
        source = f"{provider or 'Unknown provider'} assay {assay}"
    else:
        source = f"{provider or 'Unknown provider'} · edges.csv record {index}"
    extra = {"Reported "+k:clean("raw_"+k) for k in ("value","relation","type","units")} if fallback else {}
    return {"Compound":identity(a),"Target":identity(b),"Organism":organism,
            "Class":category,"Assay":assay,"Endpoint":endpoint,"Value":value or clean("raw_text_value"),
            "Qualifier":qualifier,"Unit":unit,"nM":nm,"Caution":" · ".join(caution),
            "Source":source, "Citation":clean("document"),
            "Assay organism":clean("assay_organism"),"Assay type":kind,"Format":fmt,
            "Provider":provider, "Basis":"Standardized fallback" if fallback else "Reported" if raw else "Standardized or legacy fields only",
            "Edge record":str(index),"Text value":clean("raw_text_value"),
            "Standard endpoint":clean("activity_type"),"Standard value":clean("activity_value"),
            "Standard unit":clean("units"),"Standard relation":clean("standard_relation"),
            "Compound Name":nodes.get(a,{}).get("name") or "", "Compound ID":a,
            "SMILES":(nodes.get(a,{}).get("smiles") or "").strip(),
            "Target Name":nodes.get(b,{}).get("name") or "", "Target ID":b, **extra}


def coverage(state):
    lines = state.get("log") or []
    if not isinstance(lines, list):
        return []
    result = []
    for line in lines:
        if not isinstance(line,str):
            continue
        if line.startswith("[Skipped] "):
            prefix, _, names = line[10:].partition(" | ")
            try:
                skipped = json.loads(names)
            except ValueError:
                continue
            if isinstance(skipped, list):
                result.extend(f"{prefix} · {name} | not queried" for name in skipped if isinstance(name, str))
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
            from research import file_digest
            receipt["SHA256 "+name] = file_digest(path)
    fingerprint = hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()
    return dict(run=run,rows=rows,receipt=receipt,fingerprint=fingerprint,
                excluded=excluded,coverage=coverage(state))


def database(path):
    db = sqlite3.connect(path,timeout=5)
    db.execute("""CREATE TABLE IF NOT EXISTS private_evidence(
        owner INTEGER NOT NULL, run TEXT NOT NULL, payload TEXT NOT NULL,
        PRIMARY KEY(owner,run))""")
    return db


def revision(saved):
    return hashlib.sha256(json.dumps(saved,sort_keys=True).encode()).hexdigest() if saved else None


def chosen_rows(data, ids, fingerprint):
    if data["fingerprint"] != fingerprint:
        raise HTTPException(409,"Run changed. Reopen it before continuing.")
    if not ids or len(set(ids))!=len(ids) or min(ids)<0 or max(ids)>=len(data["rows"]):
        raise HTTPException(422,"Choose distinct measurements from this run.")
    return [data["rows"][i] for i in ids]


def save(path, owner, run, data, selection):
    ids = selection.rows
    if not selection.project.strip() or len(ids)>500:
        raise HTTPException(422,"Name the project and select 1–500 measurements.")
    rows = chosen_rows(data, ids, selection.fingerprint)
    payload = dict(data,indices=ids,rows=rows,
                   notes=selection.notes,project=selection.project)
    with closing(database(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT payload FROM private_evidence WHERE owner=? AND run=?",
                         (owner,run)).fetchone()
        previous = json.loads(old[0]) if old else None
        if revision(previous) != selection.previous_revision:
            raise HTTPException(409,"Another save changed this shortlist. Reopen the run before replacing it.")
        if previous and restore_selection(data,previous)["fingerprint"] != data["fingerprint"]:
            raise HTTPException(409,"Source records changed. The previous snapshot is protected. Use Download selected rows.")
        db.execute("INSERT OR REPLACE INTO private_evidence VALUES(?,?,?)",
                   (owner,run,json.dumps(payload)))
    return {"selected":len(ids),"revision":revision(payload)}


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
    # The displayed attribution changed. Require both original files, edge
    # number and every other field to match. Never rewrite a saved workbook.
    if ids and all(i is not None and all(data["rows"][i].get(k)==v for k,v in row.items() if k!="Source")
                   for i, row in zip(ids, saved["rows"])):
        return dict(saved, indices=ids, fingerprint=data["fingerprint"])
    return saved


def projects(path, owner):
    with closing(database(path)) as db:
        return [dict(run=k,project=json.loads(v)["project"]) for k,v in
                db.execute("SELECT run,payload FROM private_evidence WHERE owner=?",(owner,))]


COHORT = ("Target", "Organism", "Class", "Assay", "Endpoint", "Format", "Assay organism")


def cohort_preview(rows):
    from collections import Counter
    structures = [structure(molecular_fields(row).get("SMILES",""))[0] for row in rows]
    counts = Counter(structures)
    result = []
    for i, row in enumerate(rows):
        reason = []
        if not structures[i]:
            reason.append("missing structure" if not molecular_fields(row).get("SMILES") else "invalid structure")
        if not row["nM"]:
            reason.append("incompatible concentration")
        if row.get("Basis")=="Standardized fallback" or "conflicting qualifiers" in row.get("Caution",""):
            reason.append("verify incomplete or conflicting source fields")
        if row["Qualifier"] != "=":
            reason.append("censored or unknown relation")
        if any(not row.get(k) or row[k].lower() in ("unknown","unclassified","—") for k in COHORT[:5]):
            reason.append("incomplete assay context")
        if not row.get("Format") or row["Format"].lower() in ("unknown","unclassified","—"):
            reason.append("missing assay format")
        if not row.get("Citation"):
            reason.append("missing citation")
        result.append(dict(key=[row.get(k,"") for k in COHORT]+[row.get("Provider","")], smiles=structures[i],
                           duplicate=bool(structures[i] and counts[structures[i]]>1),
                           reason=", ".join(reason)))
    return result


def cohort_export(data, ids, fingerprint):
    if data["fingerprint"] != fingerprint:
        raise HTTPException(409,"Run changed. Reload the evidence.")
    chosen_rows(data,ids,fingerprint)
    preview = cohort_preview(data["rows"])
    if not ids or min(ids)<0 or max(ids)>=len(preview) or len(ids)>500:
        raise HTTPException(422,"Select 1–500 measurements")
    if any(preview[i]["reason"] or preview[i]["key"]!=preview[ids[0]]["key"] for i in ids):
        raise HTTPException(422,"Choose eligible rows from one assay cohort")
    manifest = [["Edge record","Decision","Reason","Repeated structure","Canonical isomeric SMILES","Source","Citation"]]
    for i,r in enumerate(data["rows"]):
        m = preview[i]
        manifest.append([r["Edge record"], "Included" if i in ids else "Excluded",
                         m["reason"] or ("" if i in ids else "Different assay cohort" if m["key"]!=preview[ids[0]]["key"] else "Not selected"),m["duplicate"],m["smiles"],r.get("Source",""),r.get("Citation","")])
    selected = [dict(molecular_fields(data["rows"][i]), **{
        "Canonical isomeric SMILES":preview[i]["smiles"],
        "Repeated structure":preview[i]["duplicate"]}) for i in ids]
    return download(dict(data, rows=selected, manifest=manifest,
                         project="QSAR cohort v1", notes="Exact concentrations only. Repeated structures retained. Verify assay protocol and missing metadata."))


def compound_workbook(rows):
    from openpyxl.cell import WriteOnlyCell
    wb = Workbook(write_only=True)
    sheet = wb.create_sheet("Compound view")
    sheet.freeze_panes = "A2"
    sheet.append(["Compound Name", "Known assay IDs", "Median pChEMBL", "Range", "Measurements", "Targets",
                  "MW (g/mol)", "XLogP3", "TPSA (Å²)", "H-bond donors", "H-bond acceptors",
                  "Rot. bonds", "Lipinski", "Compound ID", "SMILES", "Structure status"])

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
        values = [row["name"], row["evidence_count"], row["potency_score"],
                  f"{lo:.2f}–{hi:.2f}" if lo is not None and hi is not None else None,
                  row["datapoints"], row["target_count"], row.get("molecular_weight"),
                  *(props.get(k) for k in ("xlogp","tpsa","hbd","hba","rotatable_bonds","lipinski_violations")),
                  row["uid"],row.get("smiles"),structure(row.get("smiles") or "")[1]]
        sheet.append([literal(value) for value in values])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="compound-view.xlsx"',
                             "Cache-Control": "private, no-store"})


def download(data, title="Shortlist"):
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.utils import get_column_letter
    from itertools import chain
    wb = Workbook(write_only=True)

    def sheet(name, headers, records, numeric=()):
        ws = wb.create_sheet(name)
        ws.freeze_panes = "A2"
        for i,key in enumerate(headers,1):
            ws.column_dimensions[get_column_letter(i)].width = 38 if key in ("SMILES","Citation","Source","Notes","Value","Canonical isomeric SMILES") else max(17,len(key)+4)
        ws.append(headers)
        count = 1
        for values in records:
            count += 1
            cells = []
            for key,v in zip(headers,values):
                if key in numeric and v not in ("",None):
                    cells.append(float(v))
                else:
                    cell = WriteOnlyCell(ws,value=str(v) if v is not None else "")
                    cell.data_type = "s"
                    cells.append(cell)
            ws.append(cells)
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{count}"

    rows = data["rows"]
    manifest = data.get("manifest")
    if max(len(rows)+1,len(manifest or [])) > 1048576:
        raise HTTPException(422,"Too many rows for one Excel sheet. Narrow your selection.")
    # Check before openpyxl can truncate a value.
    for values in chain((r.values() for r in rows),manifest or [],[data["receipt"].values()]):
        if any(isinstance(v,str) and len(v)>32767 for v in values):
            raise HTTPException(422,"A value exceeds the Excel cell limit.")
    def exported(row):
        r = molecular_fields(row)
        return dict(r, **{"Structure status":structure(r.get("SMILES",""))[1]})
    columns = list(exported(rows[0]))
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    if manifest:
        sheet("Selection manifest",manifest[0],iter(manifest[1:]))
        title = "Cohort"
    sheet(title,columns,([row.get(k,"") for k in columns] for row in map(exported,rows)),("nM",))
    sheet("Citations",["Source","Citation"],([r["Source"],r["Citation"]] for r in rows))
    if title in ("Shortlist","Cohort"):
        sheet("Project",["Run","Project","Notes"],[[data["run"],data.get("project"),data.get("notes")]])
    sheet("Receipt",["Field","Value"],[["Run",data["run"]],["Selected",len(rows)],
          ["Missing fields","Blank cells indicate unavailable metadata."],*data["receipt"].items()])
    out = io.BytesIO()
    wb.save(out)
    return Response(out.getvalue(),media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Cache-Control":"private, no-store","Content-Disposition":f'attachment; filename="{title.lower().replace(" ","-")}.xlsx"' })
