"""Offline release contract. Optionally put the original exporter on PYTHONPATH as legacy_export."""
import asyncio
from io import BytesIO
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pytest

import app
import enrich_exports
import evidence
import scigraph


@pytest.fixture
def run(tmp_path, monkeypatch):
    folder = tmp_path / "fixture"
    folder.mkdir()
    monkeypatch.setattr(app, "EXPORTS_DIR", tmp_path)
    monkeypatch.setattr(app, "SEARCH_DB", tmp_path / "search.db")
    app._init_db()
    monkeypatch.setattr(app._billing.auth, "current_user_optional",
                        lambda r: {"id":int(r.headers["actor"])} if "actor" in r.headers else None)
    nodes = ["uid:ID,name,:LABEL,smiles,molecular_weight", "TARGET:T,T,Target,,", "TARGET:X,X,Target,,"]
    edges = [":START_ID,:END_ID,:TYPE,activity_type,activity_value,units,pchembl_value,document,standard_relation"]
    for i in range(12):
        name = "=1+2" if i == 2 else f"Compound {i:02}"
        nodes.append(f"COMPOUND:{i},{name},Compound,CC,{100+i if i else ''}")
        edges.append(f"COMPOUND:{i},TARGET:{'X' if i==11 else 'T'},BINDS,Ki,{i+1},nM,{9-i/10},DOC{i},=")
    (folder/"nodes.csv").write_text("\n".join(nodes)+"\n")
    (folder/"edges.csv").write_text("\n".join(edges)+"\n")
    state = dict(owner_user_id=1,status="completed",export_dir=str(folder),query="fixture")
    monkeypatch.setitem(app.searches, "fixture", state)
    return TestClient(app.app, headers={"actor":"1"}), folder, state


def generate(module, folder):
    with patch.object(module, "enrich_compounds", lambda nodes, edges:
                      {k:v for k,v in nodes.items() if k.startswith("COMPOUND:")}), \
         patch.object(module, "enrich_publications", return_value={}):
        module.run_enrichment(str(folder), skip_images=True)
    return (folder/"enriched_data.xlsx").read_bytes()


def test_original_schema(run):
    import os
    if os.environ.get("REQUIRE_LEGACY_EXPORT")=="1":
        import legacy_export as legacy
    else:
        legacy = pytest.importorskip("legacy_export")
    client, folder, _ = run
    old = generate(legacy, folder)
    new = generate(enrich_exports, folder)
    before, after = [load_workbook(BytesIO(blob)) for blob in (old,new)]
    assert before.sheetnames == after.sheetnames
    for sheet in before.sheetnames:
        def cells(book):
            return [[(c.value,c.data_type) for c in row] for row in book[sheet]]
        assert cells(before)==cells(after), sheet
    assert [after[s].max_row-1 for s in ("Compounds","Activity Evidence","All Relations")]==[12]*3
    (folder/"enriched_data.xlsx").write_bytes(old)
    (folder/"graph.graphml").write_text("<graphml/>")
    frozen={f.name:f.read_bytes() for f in folder.iterdir() if f.suffix in {".csv",".graphml"}}
    for phase in ("before","after"):
        if phase=="after":
            exercise(client,old)
        for name,content in frozen.items():
            response=client.get(f"/api/exports/{name}?search_id=fixture",headers={"actor":"1"})
            assert response.status_code==200 and response.content==content


@pytest.mark.parametrize("kind", ["ligand","protein"])
def test_view(run,kind):
    client, folder, state = run
    state["query_type"]=kind
    exercise(client,generate(enrich_exports,folder))


def exercise(client,original):
    path="/api/search/fixture/"
    full="/api/exports/enriched_data.xlsx?search_id=fixture"
    assert client.get(full).content==original
    for filters, count in [({},12), ({"target":"TARGET:T"},11), ({"min_pchembl":8.5},6), ({"min_pchembl":12},0)]:
        intel=client.get(path+"decision-intel",params=filters).json()
        rows=intel["feasibility"]["compounds"]
        assert len(rows)==count
        for reverse in (False,True):
            ordered=sorted(rows,key=lambda r:r["name"],reverse=reverse)
            body=dict(filters,order=[r["uid"] for r in ordered])
            response=client.post(path+"compound-view",json=body)
            if not count:
                assert response.status_code==422
                continue
            sheet=load_workbook(BytesIO(response.content)).active
            assert sheet.max_row==count+1 and sheet.max_column==16
            assert [c.value for c in sheet["A"][1:]]==[r["name"] for r in ordered]
            assert all(c.data_type=="s" for c in sheet["A"])
            assert [r["Compound ID"] for r in records_in(sheet)]==[r["uid"] for r in ordered]
            assert all(r["SMILES"]=="CC" and r["Structure status"]=="Valid" for r in records_in(sheet))
            assert next(r[6].value for r in list(sheet.rows)[1:] if r[0].value=="Compound 00") is None
            assert client.post(path+"compound-view",json=dict(body,order=body["order"][:-1])).status_code==409
    data=client.get(path+"evidence").json()
    assert client.put(path+"shortlist",json=dict(project="P",notes="private",rows=[0],fingerprint=data["fingerprint"])).status_code==200
    assert client.get(full).content==original
    assert client.post(path+"compound-view",json={"order":["x"]},headers={"actor":"2"}).status_code==404
    del client.headers["actor"]
    assert client.post(path+"compound-view",json={"order":["x"]}).status_code==401


def test_identity_lookup(run,monkeypatch):
    client, _, _ = run
    source=Mock()
    monkeypatch.setattr(app._requests,"get",source)
    def lookup(q,kind):
        return client.post("/api/identity-options",json=dict(query=q,query_type=kind)).json()
    assert lookup("CHEMBL203","protein")["options"]==[]
    source.assert_not_called()
    source.return_value.json.return_value={"targets":[
        dict(target_chembl_id=f"CHEMBL{i}",synonyms=["ABC"],organism=species)
        for i,species in enumerate(["Human","Mouse"])]}
    assert [x["species"] for x in lookup("ABC","protein")["options"]]==["Human","Mouse"]
    source.return_value.json.return_value={"molecules":[
        dict(molecule_chembl_id=f"CHEMBL{i}",pref_name="X",molecule_structures={"canonical_smiles":s})
        for i,s in enumerate(["C[C@H](O)Cl","C[C@@H](O)Cl"])]}
    assert len(lookup("X","ligand")["options"])==2
    assert lookup("Y","ligand")=={"options":[],"status":"checked"}
    source.return_value.json.return_value={"molecules":[
        dict(molecule_chembl_id=f"CHEMBL{i}",pref_name=name,
             molecule_hierarchy={"parent_chembl_id":parent})
        for i,(name,parent) in enumerate([("Drug","CHEMBL0"),("Drug hydrochloride","CHEMBL0"),
                                         ("(R)-Drug","CHEMBL2"),("Drug analog","CHEMBL3")])]}
    assert [x["id"] for x in lookup("Drug","ligand")["options"]]==["CHEMBL0","CHEMBL1","CHEMBL2"]
    assert [x["id"] for x in lookup("Drug hydrochloride","ligand")["options"]]==["CHEMBL1"]
    source.side_effect=app._requests.Timeout()
    assert "unavailable" in lookup("X","ligand")["status"]


def test_checked_zero_and_incomplete():
    assert evidence.coverage({})==[]
    for pages,expected in [([{"molecules":[]}],"checked"),([None],"unavailable"),
                           ([{"molecules":[],"page_meta":{"next":"next"}}],"capped")]:
        c=scigraph.ChEMBLConnector(None,None)
        c._safe_get=AsyncMock(side_effect=pages)
        asyncio.run(c.search(None,"X","ligand"))
        assert expected in c.coverage_status
    c=scigraph.ChEMBLConnector(None,None)
    c._safe_get=AsyncMock(side_effect=[{"targets":[dict(target_chembl_id="CHEMBL203",pref_name="EGFR")]},
        {"activities":[{"molecule_chembl_id":"CHEMBL1","standard_type":"Ki","standard_value":"2","standard_units":"nM"}],"page_meta":{"next":"next"}},None])
    entities,relations=asyncio.run(c.search(None,"EGFR","protein"))
    assert entities and relations and "partial" in c.coverage_status


def test_pathway_ids_and_owner(run):
    client, folder, _ = run
    (folder/"nodes.csv").write_text("uid:ID,name,:LABEL,canonical_id,organism\n"
        "PATHWAY:REACTOME:R-HSA-123,Fixture,Pathway,R-HSA-123,Homo sapiens\n"
        "TARGET:T,T,Target,T,Homo sapiens\n")
    (folder/"edges.csv").write_text(":START_ID,:END_ID,:TYPE\nTARGET:T,PATHWAY:REACTOME:R-HSA-123,IN_PATHWAY\n")
    uri="/api/search/fixture/pathways"
    row,=client.get(uri).json()["rows"]
    assert (row["mapped"],row["accession"],row["species"])==("TARGET:T","R-HSA-123","Homo sapiens")
    assert client.get(uri,headers={"actor":"2"}).status_code==404


def test_driver_override_and_no_fallback(monkeypatch):
    import subprocess, sys
    monkeypatch.setenv("DATABASE_URL","postgresql://127.0.0.1:1/fixture")
    monkeypatch.setenv("BILLING_DRIVER","sqlite")
    subprocess.run([sys.executable,"-c","import db; assert not db.USE_POSTGRES"],check=True)
    monkeypatch.setenv("BILLING_DRIVER","auto")
    subprocess.run([sys.executable,"-c",
        "import db, billing_store as b; assert db.USE_POSTGRES; assert not b.ensure_schema(); assert db.USE_POSTGRES"],
        check=True,capture_output=True,timeout=25)


def test_identity_second_page_and_partial(run,monkeypatch):
    client,_,_=run
    def fetch(url,params,timeout):
        response=Mock()
        response.json.return_value={"page_meta":{"next":"more"},"targets":[dict(
            target_chembl_id="CHEMBL"+str(params["offset"]),pref_name="Tubulin beta",
            organism="Fixture", target_components=[dict(accession="P12345")])]}
        return response
    monkeypatch.setattr(app._requests,"get",fetch)
    response=client.post("/api/identity-options",json={"query":"Tubulin","query_type":"protein"}).json()
    assert len(response["options"])==3 and "partial" in response["status"]
    assert response["options"][1]["accessions"]==["P12345"]


@pytest.mark.parametrize("cls,query,kind,response,expected", [
    (scigraph.UniProtConnector,"Tubulin","protein",{"results":[]},"checked"),
    (scigraph.UniProtConnector,"Tubulin","protein",None,"unavailable"),
    (scigraph.BindingDBConnector,"P12345","protein",{"getLindsByUniprotResponse":{"bdb.affinities":[]}},"checked"),
    (scigraph.BindingDBConnector,"P12345","protein",{},"unavailable"),
    (scigraph.BindingDBConnector,"aspirin","ligand",{"IdentifierList":{"CID":[1,2]}},"ambiguous"),
    (scigraph.PubChemConnector,"CID:2244","ligand",{"PropertyTable":{"Properties":[]}},"checked"),
    (scigraph.PubChemConnector,"CID:2244","ligand",None,"unavailable"),
])
def test_source_states(cls,query,kind,response,expected):
    connector=cls(None,None)
    connector._safe_get=AsyncMock(return_value=response)
    asyncio.run(connector.search(None,query,kind))
    assert expected in connector.coverage_status
    if query=="Tubulin":
        assert "/search?" in connector._safe_get.call_args.args[1]


@pytest.mark.parametrize("hop",[0,1])
def test_deadline_retains_completed_graph_and_coverage(monkeypatch,capsys,hop):
    class Fast:
        NAME="Fast"
        async def search(self,*args):
            nodes=[scigraph.Entity(uid=uid,entity_type=kind,preferred_name=uid,canonical_id=uid)
                   for uid,kind in [("COMPOUND:A",scigraph.EntityType.COMPOUND),("TARGET:T",scigraph.EntityType.TARGET)]]
            edge=scigraph.Relation(source_uid=nodes[0].uid,target_uid=nodes[1].uid,
                                   relation_type=scigraph.RelationType.BINDS,evidence=[])
            return nodes,[edge]
    class Slow:
        NAME="Slow"
        async def search(self,*args):
            await asyncio.Event().wait()
    class Silent:
        NAME="Silent"
        async def search(self,*args):
            return [],[]
    class Skipped(Fast):
        NAME="Skipped"
    monkeypatch.setattr(scigraph.QueryRouter,"route",lambda q:["Fast","Slow","Silent"])
    resolver=scigraph.EntityResolver(scigraph.UniversalIDTranslator())
    engine=scigraph.RecursiveGraphExpander([Fast(),Slow(),Silent(),Skipped()],resolver)
    engine.QUERY_TIMEOUT=0.1
    asyncio.run(engine._expand_query("fixture",None,"protein",hop,{}))
    assert set(resolver.entities)=={"COMPOUND:A","TARGET:T"}
    assert len(resolver.relations)==1
    outcomes=evidence.coverage(dict(log=capsys.readouterr().out.splitlines()))
    assert len(outcomes)==5 and all(x.startswith(f"Hop {hop+1} ") for x in outcomes)
    for label in ("Fast | records returned","Slow | timeout","Silent | unknown","Skipped | not queried","| Partial"):
        assert any(label in line for line in outcomes)
    assert not any("Slow | records" in line for line in outcomes)


def records_in(sheet):
    headers,*values = list(sheet.values)
    return [dict(zip(headers,r)) for r in values]


@pytest.mark.parametrize("kind", ["protein","ligand"])
def test_measurements_and_snapshot_conflicts(run,kind):
    client, folder, state = run
    state["query_type"]=kind
    base="/api/search/fixture/"
    structures=["C[C@H](O)Cl","C[C@@H](O)Cl","CC.[Na+]","","bad!"]
    (folder/"nodes.csv").write_text("uid:ID,name,:LABEL,smiles,organism\nTARGET:T,Exact,Target,,Human\n"+
        "".join(f"COMPOUND:{i},Same name,Compound,{s},\n" for i,s in enumerate(structures)))
    edges=folder/"edges.csv"
    edges.write_text(":START_ID,:END_ID,:TYPE,assay_id,assay_type,assay_organism,assay_format,activity_type,activity_value,units,standard_relation,document,activity_id\n"+
        "".join(f"COMPOUND:{i%5},TARGET:T,BINDS,A,B,Human,single protein,Ki,{i+1}.50,uM,{'<' if i==5 else '='},D{i},{i}\n" for i in range(73)))
    data=client.get(base+"evidence").json()
    assert len(data["rows"])==73
    download=base+"measurements.xlsx"
    def export(ids,scope):
        return dict(rows=ids,scope=scope,fingerprint=data["fingerprint"])
    for scope in ["selected","filtered"]:
        for ids in [list(range(73)),list(reversed(range(73))),[72,5,0,4,3]]:
            response=client.post(download,json=export(ids,scope))
            wb=load_workbook(BytesIO(response.content))
            assert "Project" not in wb.sheetnames
            rows=records_in(wb.active)
            assert [r["Edge record"] for r in rows]==[str(i+1) for i in ids]
            for i,r in zip(ids,rows):
                assert r["Compound ID"]==f"COMPOUND:{i%5}" and r["Compound Name"]=="Same name"
                assert (r["SMILES"] or "")==structures[i%5]
                assert r["Structure status"]==["Valid","Valid","Valid","Missing","Invalid"][i%5]
                assert r["Target ID"]=="TARGET:T" and r["Target Name"]=="Exact" and r["Organism"]=="Human"
                assert r["Value"]==f"{i+1}.50" and r["Qualifier"]==("<" if i==5 else "=")
                assert r["Unit"]=="uM" and r["nM"]==(i+1.5)*1000 and r["Citation"]==f"D{i}"
                assert r["Assay"]=="A" and r["Assay type"]=="B"
    for ids in ([],[0,0],[-1],[73]):
        assert client.post(download,json=export(ids,"selected")).status_code==422
    assert client.post(download,json=export([0],"selected"),headers={"actor":"2"}).status_code==404
    selection=dict(rows=[72,5,0],project="A",notes="=private",fingerprint=data["fingerprint"])
    res=client.put(base+"shortlist",json=selection)
    revision=res.json()["revision"]
    assert client.put(base+"shortlist",json=selection).status_code==409
    updated=dict(selection,rows=[1,0],previous_revision=revision)
    assert client.put(base+"shortlist",json=updated).status_code==200
    assert client.put(base+"shortlist",json=updated).status_code==409
    saved=client.get(base+"evidence").json()
    assert saved["saved"]["indices"]==[1,0]
    cohort=dict(rows=[72,1,0],fingerprint=data["fingerprint"])
    wb=load_workbook(BytesIO(client.post(base+"cohort",json=cohort).content))
    included=records_in(wb["Cohort"])
    assert [r["Compound ID"] for r in included]==["COMPOUND:2","COMPOUND:1","COMPOUND:0"]
    assert [r["Canonical isomeric SMILES"] for r in included]==[structures[i] for i in [2,1,0]]
    assert all(isinstance(r["nM"],(float,int)) and r["Source"] and r["Citation"] and r["Repeated structure"] for r in included)
    manifest=records_in(wb["Selection manifest"])
    assert len(manifest)==73 and "structure" in manifest[3]["Reason"] and "censored" in manifest[5]["Reason"]
    for i in (3,4,5):
        assert client.post(base+"cohort",json=dict(cohort,rows=[i])).status_code==422
    edges.write_text(edges.read_text().replace("1.50,uM","2.50,uM"))
    fresh=client.get(base+"evidence").json()
    assert client.post(download,json=export([0],"selected")).status_code==409
    assert client.put(base+"shortlist",json=dict(updated,previous_revision=fresh["revision"],fingerprint=fresh["fingerprint"])).status_code==409
    previous=load_workbook(BytesIO(client.get("/api/shortlists/fixture/excel").content))
    assert [r["Value"] for r in records_in(previous["Shortlist"])]==["2.50","1.50"]
    assert previous["Project"]["C2"].data_type=="s"



@pytest.mark.parametrize("kind", ["protein","ligand"])
def test_large_private_snapshot_and_exact_molecules(run, kind):
    client, folder, state = run
    state["query_type"]=kind
    nodes=folder/"nodes.csv"
    nodes.write_text("uid:ID,name,:LABEL,smiles,organism\nTARGET:T,T,Target,,Human\n"+
                     "".join(f"COMPOUND:{i},Same name,Compound,{'C'*i},\n" for i in range(1,41))+
                     "COMPOUND:41,Same name,Compound,C[C@H](O)Cl,\n"
                     "COMPOUND:42,Same name,Compound,C[C@@H](O)Cl,\n"
                     "COMPOUND:43,Same name,Compound,CCO.[Na+],\n"
                     "COMPOUND:44,Same name,Compound,,\n"
                     "COMPOUND:45,Same name,Compound,bad!,\n")
    (folder/"edges.csv").write_text(":START_ID,:END_ID,:TYPE,activity_type,activity_value,units,activity_id\n"+
        "".join(f"COMPOUND:{41+i%2},TARGET:T,BINDS,Ki,{i+1},nM,{i}\n" for i in range(1247)))
    base="/api/search/fixture/"
    saved="/api/shortlists/fixture"
    profile=base+"compound?uid=COMPOUND:"
    rows=client.get(base+"evidence").json()
    assert rows["shortlist_limit"]==10000
    assert client.get(base+"discovery").json()["capped"]>=2
    a,b=[client.get(profile+i).json() for i in ("41","42")]
    assert a["smiles"]!=b["smiles"] and "<svg" in a["svg"] and a["formula"]=="C2H5ClO"
    assert client.get(profile+"41&three_d=true").json()["atoms"]
    assert "." in client.get(profile+"43").json()["smiles"]
    assert client.get(profile+"43&three_d=true").status_code==422
    for i in ("44","45"):
        assert client.get(profile+i).status_code==422
    assert client.get(profile+"46").status_code==404
    with nodes.open("a") as out:
        out.write(f"COMPOUND:47,Large,Compound,{'C'*118},\n")
    assert "<svg" in client.get(profile+"47").json()["svg"]
    assert client.get(profile+"47&three_d=true").status_code==422
    body=dict(rows=list(range(1247)),fingerprint=rows["fingerprint"],project="My project",notes="My notes")
    for invalid in ([],[1,1],[-1],[1247],list(range(10001))):
        assert client.put(base+"shortlist",json=dict(body,rows=invalid)).status_code==422
    assert client.post(base+"cohort",json=dict(rows=body["rows"],fingerprint=body["fingerprint"])).status_code==422
    response=client.put(base+"shortlist",json=body)
    assert response.status_code==200 and response.json()["selected"]==1247
    assert "content-disposition" not in response.headers
    assert client.get(base+"evidence").json()["saved"]["indices"]==body["rows"]
    assert client.get("/api/shortlists").json()==[dict(run="fixture",project="My project")]
    assert client.get(saved).json()["rows"]==rows["rows"][:60]
    assert client.get(saved+"?offset=1200").json()["rows"]==rows["rows"][1200:]
    assert "no-store" in client.get(saved).headers["cache-control"]
    private=profile+"41&saved_record=1"
    nodes.write_text(nodes.read_text().replace("C[C@H](O)Cl","CC"))
    assert client.get(profile+"41").json()["smiles"]=="CC"
    assert client.get(private).json()["smiles"]==a["smiles"]
    assert client.get(profile+"42&saved_record=1").status_code==404
    client.headers.clear()
    for path in (profile+"41",private,saved,saved+"/excel"):
        assert client.get(path).status_code==401
        assert client.get(path,headers={"actor":"2"}).status_code==404
    assert client.get("/api/shortlists",headers={"actor":"2"}).json()==[]
    assert client.get(saved, headers={"actor":"1"}).json()["notes"]=="My notes"



def test_startup_restores_after_schema_and_interruption_recovery(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path
    env=dict(os.environ, SEARCH_DB=str(tmp_path/"search.db"),
             BILLING_DRIVER="sqlite", BILLING_DB=str(tmp_path/"account.db"),
             EXPORTS_DIR=str(tmp_path/"exports"), DATABASE_URL="")
    def start(code):
        proc=subprocess.run([sys.executable,"-c",code],cwd=Path(app.__file__).parent,
                            env=env,capture_output=True,timeout=60)
        assert proc.returncode==0
        assert b"Could not restore searches" not in proc.stderr
    start("""
import app, sqlite3
with sqlite3.connect(app.SEARCH_DB) as db:
    db.execute("INSERT INTO searches(search_id,query,status) VALUES('pending','public','running')")
    db.execute("INSERT INTO searches(search_id,query,status) VALUES('complete','public','completed')")
""")
    start("""
import app
assert app.searches['pending']['status']=='failed'
assert app.searches['pending']['error']==app._INTERRUPTED_REASON
assert app.searches['complete']['status']=='completed'
""")
