import base64
import io
import json
import threading
import time
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

import app
import billing
import billing_store
import decision
import evidence
import research
import supabase_auth
from support import TEST_SUB


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(app,"SEARCH_DB",tmp_path/"search.db")
    monkeypatch.setattr(app,"EXPORTS_DIR",tmp_path)
    app._init_db()
    monkeypatch.setattr(app,"searches",{})
    monkeypatch.setenv("ACADEMY_OWNER_SUB",TEST_SUB)
    monkeypatch.setattr(supabase_auth,"SUPABASE_URL","https://auth.test")
    return TestClient(app.app)


def access(monkeypatch, method="password", confirmed=True, uid=TEST_SUB, expires=90, aal="aal1"):
    data = dict(sub=uid, aud="authenticated", exp=time.time()+expires, aal=aal,
                iss="https://auth.test/auth/v1", amr=[dict(method=method)])
    encoded = base64.urlsafe_b64encode(json.dumps(data).encode()).decode()
    monkeypatch.setattr(supabase_auth,"verify_access_token",lambda token:dict(id=uid,confirmed_email=confirmed))
    return {"Authorization":"Bearer test."+encoded+".fixture"}


@pytest.mark.parametrize("route",["access","academics","users","jobs","academic-filter"])
def test_owner_only(client, monkeypatch,route):
    def call(headers):
        url="/api/admin/"+route
        if route in ("users","academic-filter"):
            return client.post(url,headers=headers,json={})
        return client.get(url,headers=headers)
    assert call({}).status_code==401
    assert call({"X-Admin-Token":"anything"}).status_code==401
    assert call(access(monkeypatch,uid="22222222-2222-4333-8444-555555555555")).status_code==403
    assert call(access(monkeypatch,"recovery")).status_code==403
    assert call(access(monkeypatch,confirmed=False)).status_code==403
    assert call(access(monkeypatch,expires=-1)).status_code==403
    monkeypatch.setenv("ACADEMY_REQUIRE_MFA","1")
    assert call(access(monkeypatch)).status_code==403
    assert call(access(monkeypatch,aal="aal2")).status_code==200
    monkeypatch.delenv("ACADEMY_REQUIRE_MFA")
    headers=access(monkeypatch)
    ok=call(headers)
    assert ok.status_code==200,ok.text
    assert "no-store" in ok.headers["cache-control"]
    monkeypatch.setattr(supabase_auth,"verify_access_token",Mock(side_effect=RuntimeError()))
    assert call(headers).status_code==401
    monkeypatch.delenv("ACADEMY_OWNER_SUB")
    assert call(headers).status_code==404


def test_jobs_redaction_and_paging(client,monkeypatch):
    client.headers.update(access(monkeypatch))
    for i,phase in enumerate(("queued","running","failed","completed","failed")):
        app.searches[str(i)]=dict(status=phase,query="do-not-show",log=["do-not-show"],progress="do-not-show",
                                 owner_user_id=i or None,error=app._INTERRUPTED_REASON if i==4 else None)
    monkeypatch.setattr(billing_store,"get_search_owner",lambda k:None)
    assert client.get("/api/admin/jobs").json()["total"]==2
    response=client.get("/api/admin/jobs?status=all&limit=2")
    assert "do-not-show" not in response.text and len(response.json()["rows"])==2
    assert client.get("/api/admin/jobs?status=interrupted").json()["total"]==1
    assert client.get("/api/admin/jobs?ownership=unowned").json()["total"]==1
    assert client.get("/api/admin/jobs?limit=201").status_code==422


def test_run_notes_and_receipt(client,tmp_path,monkeypatch):
    root=tmp_path/"run"
    root.mkdir()
    (root/"nodes.csv").write_text('uid:ID,name\nX,"A,B"\nY,test\n')
    (root/"edges.csv").write_text(":START_ID,:END_ID,:TYPE\nX,Y,TEST\n")
    (root/"enriched_data.xlsx").write_bytes(b"untouched")
    monkeypatch.setattr(billing.auth,"current_user_optional",lambda r:dict(id=int(r.headers.get("actor",1))))
    monkeypatch.setattr(billing_store,"get_search_owner",lambda k:1)
    app.searches["run"]=dict(search_id="run",status="completed",owner_user_id=1,query="Title",created_at="2026",progress="done",elapsed_seconds=1,export_dir=str(root))
    url="/api/search/run/"
    assert client.put(url+"annotation",json=dict(project="Group",note="secret")).status_code==200
    assert client.get(url+"annotation").json()["note"]=="secret"
    assert client.get("/api/searches").json()[0]["project"]=="Group"
    receipt=client.get(url+"receipt")
    assert receipt.json()["files"]["nodes.csv"]["rows"]==2 and "secret" not in receipt.text
    assert len(receipt.json()["files"]["enriched_data.xlsx"]["sha256"])==64
    for path in ("annotation","receipt"):
        assert client.get(url+path,headers={"actor":"2"}).status_code==404
    assert research.projects(app.SEARCH_DB,2)=={}
    assert client.put(url+"annotation",json=dict(project="x",note="x"*2001)).status_code==422


def test_late_connector_outcomes_survive_log_compaction():
    skipped = [f"[Source] DB{i} | not queried" for i in range(98)]
    outcomes = ["PubChem | records returned", "ChEMBL | timeout"]
    lines = skipped + ["[Source] " + item for item in outcomes]
    summary = evidence.coverage({"log": lines + lines})
    assert summary[:2] == outcomes
    assert len(summary) == 100
    assert evidence.coverage({"log": ["[Source] " + item for item in summary]}) == summary


def test_cohort_and_coverage():
    row=dict(Compound="A · COMPOUND:A · CC",Assay="A",Format="single protein",Organism="Human",Target="T",Class="Binding",
             Qualifier="=",Endpoint="Ki",nM="5",Citation="D",Source="S")
    rows=[dict(row,**{"Edge record":str(i)}) for i in range(3)]
    rows[1]["Assay"]="other"
    rows[2]["Qualifier"]=">"
    data=dict(rows=rows,fingerprint="a",run="r",receipt={})
    preview=evidence.cohort_preview(rows)
    assert preview[0]["duplicate"] and "censored" in preview[2]["reason"]
    for ids in ([0,1],[2],[-1],[]):
        with pytest.raises(app.HTTPException):
            evidence.cohort_export(data,ids,"a")
    wb=load_workbook(io.BytesIO(evidence.cohort_export(data,[0],"a").body))
    assert wb["Cohort"].max_row==2 and wb["Selection manifest"].max_row==4
    assert wb["Citations"]["B2"].value=="D"
    assert [c.value for c in wb["Selection manifest"][2][-2:]]==["S","D"]
    assert len(evidence.coverage({"log":["searching [ChEMBL] Partial coverage", "[Source] X | timeout"]}))==2


def test_capacity_and_owner_failure(client,monkeypatch):
    monkeypatch.setattr(app,"_entitlement_for_request",lambda r:({"id":1},{}))
    monkeypatch.setattr(app,"_consume_ip_allowance",lambda *args:True)
    monkeypatch.setenv("MAX_ACTIVE_JOBS","1")
    app.searches["existing"]={"status":"queued"}
    body=dict(query="A",query_type="ligand",hops=1)
    assert client.post("/api/search",json=body).status_code==429
    app.searches.clear()
    monkeypatch.setattr(billing_store,"set_search_owner",Mock(side_effect=RuntimeError()))
    assert client.post("/api/search",json=body).status_code==503
    assert not app.searches
    monkeypatch.setattr(billing_store,"get_search_owner",Mock(side_effect=RuntimeError()))
    with pytest.raises(app.HTTPException) as exc:
        app._require_search_owner("legacy",{},None)
    assert exc.value.status_code==503


def test_concurrent_ai_and_failure(client,monkeypatch):
    gate=Mock(return_value=(123,1))
    monkeypatch.setattr(app,"_analyst_gate",gate)
    charge=Mock(return_value=True)
    monkeypatch.setattr(billing_store.db,"charge_analyst",charge)
    monkeypatch.setattr(app,"_get_providers",lambda:[])
    assert client.post("/api/analyze",json={"prompt":"x"}).status_code==503
    assert not charge.called
    ready,release=threading.Event(),threading.Event()
    def answer(req):
        ready.set()
        assert release.wait(8)
        return {"analysis":"usable"}
    monkeypatch.setattr(app,"_provider_answer",answer)
    responses=[]
    worker=threading.Thread(target=lambda:responses.append(client.post("/api/analyze",json={"prompt":"test"})))
    worker.start()
    try:
        assert ready.wait(5)
        assert client.post("/api/analyze",json={"prompt":"x"}).status_code==429
    finally:
        release.set()
        worker.join()
    assert responses[0].status_code==200 and charge.call_count==1


def test_document_scope():
    for number in ("US-S123456-A","US-R123456","US20190021252A1"):
        assert decision._is_document_row({"uid:ID":"PATENT:"+number,"patent_number":number})
    assert not decision._is_document_row({"uid:ID":"PATENTSEARCH:US123456","patent_number":"US123456"})



def test_maintenance_preserves_warnings(client):
    state=dict(search_id="warn",query="X",status="completed",log=["Z"*11000,"prefix [ChEMBL] Partial coverage after 20"],created_at="2999")
    app._save_search(state,required=True)
    app._truncate_completed_logs()
    app._restore_searches_from_db()
    assert "Partial coverage" in evidence.coverage(app.searches["warn"])[0]


def test_owner_paging_is_read_only(client,monkeypatch):
    import uuid
    client.headers.update(access(monkeypatch))
    seed=uuid.uuid4().hex
    for i in range(2):
        billing_store.create_supabase_user(str(uuid.uuid4()),seed+str(i)+"@example.test")
    pages=[]
    for offset in (0,1):
        body=client.post("/api/admin/users?limit=1&offset="+str(offset),json={"account":seed,"plan":"free"}).json()
        assert body["total"]==2 and len(body["rows"])==1
        row=body["rows"][0]
        assert row["Payment"] is None and row["Last metered"] is None
        assert not any(k in str(row).lower() for k in ("password","token","razorpay","query","secret"))
        pages.append(row["Account"])
    assert pages[0]!=pages[1]


def test_safe_unavailable_owner_db_and_legacy(client,monkeypatch):
    monkeypatch.setattr(billing_store,"get_search_owner",lambda key:None)
    app._require_search_owner("legacy",{},None)
    monkeypatch.setattr(billing_store,"get_search_owner",lambda key:5)
    monkeypatch.setattr(billing.auth,"current_user_optional",lambda r:dict(id=5))
    app._require_search_owner("restored",{},None)
    monkeypatch.setattr(billing.auth,"current_user_optional",lambda r:dict(id=6))
    with pytest.raises(app.HTTPException):
        app._require_search_owner("restored",{},None)


def test_empty_search_cannot_invent_pubchem_identity(tmp_path, monkeypatch):
    import scigraph

    async def no_sources(*args):
        return None

    monkeypatch.setattr(scigraph.RecursiveGraphExpander, "expand", no_sources)
    monkeypatch.setattr(scigraph, "DuckDBRepository", Mock())
    monkeypatch.setattr(scigraph.SearchLibraryBuilder, "build_library", Mock())
    monkeypatch.setattr(scigraph.ConnectorRegistry, "get_all", lambda: {})
    with pytest.raises(scigraph.NoSourceRecords):
        scigraph.run_automated_search("unresolved", str(tmp_path), str(tmp_path))
    assert not (tmp_path / "nodes.csv").exists()


def test_bindingdb_bound_keeps_original_value_and_missing_endpoint():
    row = evidence.measurement({":START_ID":"COMPOUND:BINDINGDB:42", ":END_ID":"TARGET:123",
        "source":"BindingDB Experimental Assay", "activity_value":"> 100", "units":"nM"}, {}, 5)
    assert row["Standard value"] == "> 100"
    assert (row["Value"], row["Qualifier"]) == ("100", ">")
    assert row["Endpoint"] == row["nM"] == ""
    assert "BindingDB" in row["Source"] and "Incomplete metadata" in row["Caution"]
