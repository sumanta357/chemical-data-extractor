from pathlib import Path
from io import BytesIO
from unittest.mock import patch
import sqlite3
import pytest
from openpyxl import load_workbook
from fastapi.testclient import TestClient
import app
import discovery
import evidence
import enrich_exports


def test_restore_only_exact_unchanged_measurements():
    hashes = {"SHA256 nodes.csv": "a", "SHA256 edges.csv": "b"}
    row = {"Edge record": "7", "Value": "2"}
    saved = dict(fingerprint="old", receipt=hashes, rows=[row], indices=[6])
    data = dict(fingerprint="new", receipt=hashes, rows=[row])
    assert evidence.restore_selection(data, saved)["indices"] == [0]
    assert saved["indices"] == [6]
    assert evidence.restore_selection(data, None) is None
    for changes in (dict(receipt={}), dict(receipt={**hashes, "SHA256 edges.csv": "c"}),
                    dict(rows=[]), dict(rows=[dict(row, Value="3")])):
        assert evidence.restore_selection(dict(data, **changes), saved) is saved
    old = dict(saved, rows=[dict(row, Source="ChEMBL activity 7")])
    revised = dict(data, rows=[dict(row, Source="Fixture activity 7", Provider="Fixture")])
    assert evidence.restore_selection(revised, old)["indices"] == [0]
    assert old["rows"][0]["Source"] == "ChEMBL activity 7"
    assert evidence.restore_selection(dict(revised, receipt={}), old) is old


def test_cohort_separates_providers_and_uses_recorded_attribution():
    record = {":START_ID":"COMPOUND:C",":END_ID":"TARGET:T","assay_id":"A1","activity_id":"7","source":"Fixture"}
    row = evidence.measurement(record, {}, 1)
    assert row["Source"] == "Fixture activity 7"
    assert evidence.measurement(dict(record,source=""),{},1)["Source"] == "Unknown provider activity 7"
    first,second = evidence.cohort_preview([row,dict(row,Provider="Other")])
    assert first["key"] != second["key"]


def test_cap_and_identity(tmp_path):
    rows = ["uid:ID,name,smiles,synonyms"]
    rows += [f"COMPOUND:{i},same,{'C'*i}," for i in range(1,42)]
    rows += ["COMPOUND:late,late,[CH4],alias|another","TARGET:T,T,,"]
    (tmp_path/"nodes.csv").write_text("\n".join(rows))
    (tmp_path/"edges.csv").write_text(":START_ID,:END_ID\nTARGET:T,COMPOUND:late\n")
    data = discovery.analyze(tmp_path)
    assert data["partial"] and data["capped"]==1 and len(data["compounds"])==40
    assert data["compounds"][0]["aliases"]==["same","late","alias","another"]
    assert data["compounds"][0]["sources"]==["COMPOUND:1","COMPOUND:late"]
    assert data["targets"][0]["ids"]==[0]
    assert len(discovery.identify(data,"same")["compounds"])==40
    assert discovery.identify(data,"aspirin")["warning"]
    assert len(discovery.identify(data,"aspirin")["compounds"])==40


def test_distinct_stereo_parent_salt(tmp_path):
    (tmp_path/"nodes.csv").write_text("uid:ID,name,smiles\n" + "".join(
        f"COMPOUND:{i},same,{s}\n" for i,s in enumerate(
            ["N[C@H](C)C(=O)O","N[C@@H](C)C(=O)O","NC(C)C(=O)O","NC(C)C(=O)[O-].[Na+]"])))
    (tmp_path/"edges.csv").write_text(":START_ID,:END_ID\n")
    assert len(discovery.identify(discovery.analyze(tmp_path),"same")["compounds"])==4


def test_context_is_not_a_measurement(tmp_path):
    (tmp_path/"nodes.csv").write_text("uid:ID,name\nCOMPOUND:A,A\nTARGET:T,T\n")
    (tmp_path/"edges.csv").write_text(":START_ID,:END_ID,assay_id,activity_value\n"
        "COMPOUND:A,TOX:1,PUBCHEM-TOX-2244,10\nCOMPOUND:A,TARGET:T,A1,unknown\n"
        "COMPOUND:A,TARGET:T,A2,NaN\nCOMPOUND:A,TARGET:T,A3,0.04\n")
    result=evidence.read(tmp_path,"run",{})
    assert result["excluded"]==3
    assert [r["Assay"] for r in result["rows"]]==["A3"]
    assert result["receipt"]["edges"]==4


def test_units():
    e={":START_ID":"COMPOUND:A",":END_ID":"TARGET:B","raw_value":"2.00","raw_type":"Ki",
       "raw_relation":"<","raw_units":"μM","assay_type":"B"}
    r=evidence.measurement(e,{},1)
    assert r["Class"]=="Binding" and r["nM"]=="2000" and r["Qualifier"]=="<"
    assert "Incomplete" in r["Caution"] and "Qualified" in r["Caution"]
    assert evidence.measurement(dict(e,raw_units="mg/L"),{},2)["nM"]==""
    assert evidence.measurement(dict(e,assay_type="F"),{},3)["Class"]=="Functional"
    assert evidence.measurement(dict(e,assay_format="cell-based format"),{},4)["Class"]=="Cell-based"


def test_private_and_workbooks(tmp_path,monkeypatch):
    folder=tmp_path/"job"
    folder.mkdir()
    db=tmp_path/"search.db"
    monkeypatch.setattr(app,"SEARCH_DB",db)
    monkeypatch.setattr(app,"EXPORTS_DIR",tmp_path)
    app._init_db()
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO searches(search_id,query,status) VALUES('job','test','completed')")
    with sqlite3.connect(db) as conn, sqlite3.connect(tmp_path/"old") as backup:
        conn.backup(backup)
    (folder/"nodes.csv").write_text("uid:ID,name,:LABEL,smiles\nCOMPOUND:A,A,Compound,CC\nTARGET:T,T,Target,\n")
    (folder/"edges.csv").write_text(":START_ID,:END_ID,:TYPE,activity_type,activity_value,units,assay_id,standard_relation,document\n"
        "COMPOUND:A,TARGET:T,BINDS,Ki,1.50,nM,A1,<,CHEMBL1\nCOMPOUND:A,TARGET:T,INHIBITS,IC50,12,nM,A2,=,CHEMBL2\n")
    with patch.object(enrich_exports,"enrich_compounds",lambda nodes,edges:{"COMPOUND:A":nodes["COMPOUND:A"]}),patch.object(enrich_exports,"enrich_publications",return_value={}):
        enrich_exports.run_enrichment(str(folder),skip_images=True)
    file=folder/"enriched_data.xlsx"
    original=file.read_bytes()
    full=load_workbook(file)
    assert full.sheetnames==["Summary","Compounds","Inhibitor Activities","Activity Evidence","Publications","PDB Structures","All Relations","Patents"]
    assert full["Activity Evidence"].max_column==16
    assert [full[s].max_row for s in ("Compounds","Activity Evidence","All Relations")]==[2,3,3]
    monkeypatch.setitem(app.searches,"job",dict(owner_user_id=1,status="completed",export_dir=str(folder),query="test"))
    monkeypatch.setattr(app._billing.auth,"current_user_optional",lambda r:{"id":int(r.headers["actor"])} if "actor" in r.headers else None)
    client=TestClient(app.app)
    url="/api/search/job/"
    assert client.get(url+"evidence").status_code==401
    for retired in ("/api/example/tubulin","/api/example/tubulin/excel"):
        assert client.get(retired).status_code==404
    assert not any("review" in r.path for r in app.app.routes if hasattr(r,"path"))
    client.headers["actor"]="1"
    data=client.get(url+"evidence").json()
    body=dict(project="Project",notes="=1+1",rows=[0],fingerprint=data["fingerprint"])
    assert client.put(url+"shortlist",json=body).status_code==200
    path="/api/shortlists/job/excel"
    book=load_workbook(BytesIO(client.get(path).content))
    assert book.sheetnames==["Shortlist","Citations","Project","Receipt"]
    assert book["Shortlist"].max_row==2 and book["Shortlist"]["G2"].value=="1.50"
    assert book["Citations"]["B2"].value=="CHEMBL1" and book["Project"]["C2"].data_type=="s"
    assert client.get(url+"evidence").json()["saved"]["indices"]==[0]
    client.headers["actor"]="2"
    assert client.get(path).status_code==404 and client.get("/api/shortlists").json()==[]
    assert client.put(url+"shortlist",json=body).status_code==404
    assert client.get(url+"evidence").status_code==404 and original==file.read_bytes()
    with sqlite3.connect(tmp_path/"old") as backup, sqlite3.connect(tmp_path/"restore") as restored:
        backup.backup(restored)
        assert restored.execute("select query from searches").fetchone()==("test",)
        assert not restored.execute("select name from sqlite_master where name='private_evidence'").fetchone()
