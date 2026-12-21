"""Offline release regressions. No external providers or real customer state."""
import asyncio
from pathlib import Path
import sqlite3
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

import app
import billing
import billing_store as store
import routes_billing


def account():
    ref = uuid4().hex
    return store.create_supabase_user(ref, ref+"@example.invalid",email_verified=True)["id"]


def single(uid):
    ref = uuid4().hex
    store.create_order(ref, uid, "single", 4900, ref)
    return dict(id="pay_"+ref, order_id=ref, status="captured", amount=4900, currency="INR")


def quota(uid):
    return billing.entitlement_for(store.get_user_by_id(uid))


def test_release_and_recovery(tmp_path,monkeypatch):
    uid = account()
    billing.activate_for_payment(single(uid))
    store.increment_counters(uid,searches=3)
    monkeypatch.setattr(app,"SEARCH_DB",tmp_path/"runs.db")
    app._init_db()
    for status in ("failed","running"):
        sid = uuid4().hex
        store.set_search_owner(sid,uid)
        assert quota(uid)["searches_reserved"]==1
        app._save_search(dict(search_id=sid,query="fixture",status=status),required=True)
        if status=="running":
            app._init_db()
            store.reconcile_searches(app.SEARCH_DB)
        assert quota(uid)["searches_remaining"]==1 and store.get_search_owner(sid)==uid
        billing.record_search_usage(sid)
        assert quota(uid)["searches_completed"]==3 and quota(uid)["paid_searches_remaining"]==1


def test_upgrade_and_atomic_completion():
    uid = account()
    sid = uuid4().hex
    store.set_search_owner(sid,uid)
    billing.activate_for_payment(single(uid))
    billing.record_search_usage(sid)
    assert quota(uid)["searches_remaining"]==3 and quota(uid)["paid_searches_remaining"]==1
    assert len(store.recent_usage(uid))==1
    sid = uuid4().hex
    store.set_search_owner(sid,uid)
    from contextlib import contextmanager
    transaction = store.db.billing_transaction
    @contextmanager
    def interrupted():
        with transaction() as pair:
            yield pair
            raise RuntimeError("rollback")
    with patch.object(store.db,"billing_transaction",interrupted):
        billing.record_search_usage(sid)
    assert quota(uid)["searches_reserved"]==1 and len(store.recent_usage(uid))==1
    for _ in range(2):
        billing.record_search_usage(sid)
    assert quota(uid)["searches_completed"]==2 and len(store.recent_usage(uid))==2


def test_refunds_and_replay():
    uid=account()
    payment=single(uid)
    def refund(amount):
        refund=dict(id=payment["id"]+str(amount), payment_id=payment["id"],amount=amount,currency="INR")
        assert store.record_refund(refund)
    billing.activate_for_payment(payment)
    refund(100)
    refund(100)
    assert quota(uid)["plan"]=="free" and quota(uid)["paid_searches_remaining"]==1
    refund(4800)
    assert quota(uid)["plan"]=="free" and quota(uid)["paid_searches_remaining"]==0
    payment=single(uid)
    refund(4900)
    assert billing.activate_for_payment(payment) is None
    assert quota(uid)["plan"]=="free" and quota(uid)["paid_searches_remaining"]==0
    assert store.get_payment(payment["id"])["status"]=="refunded"


def test_reconcile_older_checkout(monkeypatch):
    uid=account()
    first=single(uid)
    single(uid)
    monkeypatch.setattr(billing,"BILLING_ENABLED",True)
    monkeypatch.setattr(billing,"rzp_request",lambda method,path: {"items":[first] if first["order_id"] in path else []})
    billing.reconcile_latest_order(store.get_user_by_id(uid))
    assert quota(uid)["plan"]=="free" and quota(uid)["paid_searches_remaining"]==1


@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(app,"SEARCH_DB",tmp_path/"runs.db")
    monkeypatch.setattr(app,"EXPORTS_DIR",tmp_path/"exports")
    monkeypatch.setattr(app,"WORKSPACE_DIR",tmp_path/"jobs")
    monkeypatch.setattr(app,"searches",{})
    monkeypatch.setattr(app,"_storage_full",False)
    app._init_db()
    folder = app.EXPORTS_DIR/"abcde123"
    folder.mkdir(parents=True)
    (folder/"nodes.csv").write_text("uid:ID,name,:LABEL,smiles\nCOMPOUND:A,A,Compound,CC\nTARGET:T,T,Target,\n")
    (folder/"edges.csv").write_text(":START_ID,:END_ID,:TYPE,activity_type,activity_value,standard_relation,units,raw_type,raw_value,raw_text_value\n"
        "COMPOUND:A,TARGET:T,MEASURED_ACTIVITY,Ki,20,>,nM,Ki,,\n"
        "COMPOUND:A,TARGET:T,MEASURED_ACTIVITY,Ki,10,=,nM,Ki,,inactive\n")
    return folder


def test_measured_bounds(files,monkeypatch):
    import enrich_exports as ex
    import evidence, decision, research
    base = dict(activity_type="Ki",activity_value="10",units="nM",activity_id="1",standard_relation="=")
    for change in (dict(raw_relation="<"),dict(standard_relation=">"),dict(standard_relation=""),
                   dict(raw_value="≤10"),dict(raw_text_value="~10")):
        edge = dict(base,pchembl_value="8",**change)
        assert decision._pchembl_value(edge) is None
        assert not ex._pchembl_for_export(edge)[2]
    cell = dict(base,assay_type="B",assay_format="cell-based format")
    assert ex._pchembl_for_export(cell)[1]=="cell-based"
    assert decision.assay_family(cell)=="cell-based"
    assert decision.assay_family(base)=="other"
    assert decision._pchembl_value(base)==8
    assert ex._pchembl_for_export(base)[0]==8
    s = dict(status="completed",export_dir=str(files),owner_user_id=1)
    app.searches[files.name]=s
    monkeypatch.setattr(app._billing.auth,"current_user_optional",lambda r:{"id":1})
    edges=asyncio.run(app.get_search_graph(files.name,object()))["edges"]
    assert "> 20" in edges[0]["data"]["label"] and edges[0]["data"]["pchembl"] is None
    assert float(edges[1]["data"]["pchembl"])==8
    data=evidence.read(files,files.name,s)
    assert [r["Value"] for r in data["rows"]]==["20","10"]
    assert data["rows"][1]["Text value"]=="inactive"
    assert all(p["reason"] for p in evidence.cohort_preview(data["rows"]))
    hits = research._digest.cache_info().hits
    receipt = research.receipt(s,app.EXPORTS_DIR)
    assert research._digest.cache_info().hits>=hits+2
    before=receipt["files"]["edges.csv"]["sha256"]
    assert before==data["receipt"]["SHA256 edges.csv"]
    (files/"edges.csv").write_text("changed\n")
    assert before!=research.file_digest(files/"edges.csv")


def test_aliases_mechanism_and_structure():
    import scigraph as sg
    import enrich_exports as ex
    for name in ("N,N-dimethylformamide","2,4-dinitrophenol","(1R,2S)-test","CHEMBL123"):
        assert sg.clean_query_terms(name)==[name]
    c=sg.ChEMBLConnector(None,None)
    c._safe_get=AsyncMock(return_value={"targets":[]})
    asyncio.run(c.search(None,"TEST","protein"))
    assert c.coverage_status=="checked · no matches"
    c._safe_get=AsyncMock(side_effect=[{"targets":[dict(target_chembl_id="CHEMBL123",pref_name="TEST",organism="Human")]},
        {"activities":[dict(molecule_chembl_id="CHEMBL2",standard_type=t,assay_type=typ,bao_label=fmt,standard_value="10",standard_units="nM")
            for t,typ,fmt in [("EC50","F","cell-based format"),("Kd","B","single protein format"),("Viability","F","cell-based format")]],
            "page_meta":{"next":None}}])
    ents,rels=asyncio.run(c.search(None,"TEST","protein"))
    assert len(rels)==3 and all("MEASURED_ACTIVITY" in str(r.relation_type) for r in rels)
    import json
    from unittest.mock import Mock
    compound=next(n for n in ents if n.uid=="COMPOUND:CHEMBL2")
    assert compound.preferred_name=="Compound CHEMBL2"
    compound.attributes["smiles"]="C[C@H](O)Cl"
    cache=Mock()
    cache.get.return_value=(json.dumps({"pref_name":"Updated name",
                                        "molecule_structures":{"canonical_smiles":"CC(O)Cl"}}),None,None)
    with patch.dict("os.environ",LOCAL_ASSAY_PROPERTIES="0"):
        asyncio.run(sg.SMILESEnricher.enrich([compound],cache))
    assert compound.preferred_name=="Updated name" and compound.attributes["smiles"]=="C[C@H](O)Cl"
    node={"name":"test",":LABEL":"Compound","smiles":"C[C@H](O)Cl"}
    with patch.object(ex,"_pubchem_smiles_properties",return_value={"smiles":"CC(O)Cl"}):
        ex.enrich_compounds({"COMPOUND:1":node},[])
    assert node["_enriched_smiles"]==node["smiles"]
    def ent(i,sm):
        return sg.Entity(uid="COMPOUND:"+i,preferred_name="Shared",entity_type=sg.EntityType.COMPOUND,
                         canonical_id=i,attributes={"smiles":sm})
    a,b=ent("A","C[C@H](O)Cl"),ent("B","C[C@@H](O)Cl")
    t=ents[0]
    for order in [[a,b,t],[b,a,t]]:
        out,dropped=sg.repoint_relation_endpoints(order,[sg.Relation(source_uid="COMPOUND:SHARED",target_uid=t.uid,relation_type="BINDS")])
        assert not out and dropped


def test_history_and_reconciliation(files,monkeypatch):
    first, other = account(), account()
    store.set_plan(first,"pro")  # enough slots for a 53-run history
    own=[]
    for i in range(53):
        sid=uuid4().hex
        uid=other if i==1 else first
        if i!=1:
            own.append(sid)
        store.set_search_owner(sid,uid)
        state=dict(search_id=sid,query="fixture",status="completed",created_at=store._iso())
        if i in (0,2):
            state["charge_search"]=int(i==0)
        app._save_search(state,required=True)
    app._restore_searches_from_db()
    assert own[0] not in app.searches and app._lookup_run(own[0])
    monkeypatch.setattr(app._billing.auth,"current_user_optional",lambda r:store.get_user_by_id(first))
    page=asyncio.run(app.list_searches(limit=20,offset=40))
    assert [s["search_id"] for s in page]==own[::-1][40:]
    for _ in range(2):
        store.reconcile_searches(app.SEARCH_DB)
    assert len(store.recent_usage(first))==1 and store.count_inflight_searches(first)==50
    report=asyncio.run(routes_billing.usage(None))
    assert report["released"]==1 and report["payments"]==[]


def test_storage_and_admission(files,monkeypatch):
    monkeypatch.setattr(app,"MAX_STORAGE_MB",1)
    (files/"large").write_bytes(b"x"*1100000)
    s=app.searches[files.name]=dict(status="running",export_dir=str(files))
    app._enforce_storage_limit()
    assert app._storage_full and files.exists()
    monkeypatch.setattr(app,"_entitlement_for_request",lambda r:({"id":1},{}))
    with pytest.raises(app.HTTPException) as exc:
        asyncio.run(app.start_search(app.SearchRequest(query="Test"),None))
    assert exc.value.status_code==503
    s["status"]="completed"
    with patch.dict(app._transfers,{files.resolve():1}):
        app._enforce_storage_limit()
        assert files.exists()
    app._enforce_storage_limit()
    assert not app._storage_full and not files.exists()


def test_workbook_recovery(files,monkeypatch):
    import sys
    monkeypatch.setenv("ENRICH_TIMEOUT_SECONDS","1")
    for cmd in ("raise SystemExit(1)","import time;time.sleep(10)",
                "from pathlib import Path;import sys;(Path(sys.argv[1])/'enriched_data.xlsx').write_bytes(b'broken')"):
        monkeypatch.setattr(app,"_enrich_command",lambda folder:[sys.executable,"-c",cmd,folder])
        assert not asyncio.run(app._build_workbook(files))
        assert not (files/"enriched_data.xlsx").exists() and app._usable_graph(files)
    uid=account()
    store.set_search_owner(files.name,uid)
    state=app.searches[files.name]=dict(search_id=files.name,query="fixture",status="completed",
        charge_search=0,error=app._PARTIAL_BOOK,owner_user_id=uid,export_dir=str(files))
    app._save_search(state,required=True)
    monkeypatch.setattr(app._billing.auth,"current_user_optional",lambda r:{"id":uid+1})
    with pytest.raises(app.HTTPException):
        asyncio.run(app.retry_workbook(files.name,object()))
    monkeypatch.setattr(app._billing.auth,"current_user_optional",lambda r:{"id":uid})
    monkeypatch.setenv("ENRICH_TIMEOUT_SECONDS","30")
    # Exercise the production exporter on a tiny graph. Outbound property
    # requests are stubbed and cannot affect the frozen input.
    cmd="""import sys
from unittest.mock import patch
import enrich_exports as ex
with patch.object(ex, '_pubchem_smiles_properties', return_value={}):
    sys.argv=['enrich_exports.py','--export-dir',sys.argv[1],'--skip-images']
    ex.main()"""
    book=files/"enriched_data.xlsx"
    with patch.object(app,"_enrich_command",side_effect=lambda folder:[sys.executable,"-c",cmd,folder]) as command:
        asyncio.run(app.retry_workbook(files.name,object()))
        saved=book.read_bytes()
        asyncio.run(app.retry_workbook(files.name,object()))
        assert command.call_count==1 and book.read_bytes()==saved
    assert not state["error"] and quota(uid)["searches_remaining"]==3


@pytest.mark.parametrize("code,graph",[(4,False),(0,False),(0,True)])
def test_runner_failure_releases(files,code,graph,caplog):
    uid=account()
    store.set_search_owner(files.name,uid)
    if not graph:
        (files/"edges.csv").unlink()
    query="fixture-sensitive-unique"
    state=app.searches[files.name]=dict(search_id=files.name,query=query,query_type="protein",hops=1,status="queued",
        created_at=store._iso(),owner_user_id=uid,export_dir=str(files),export_files=[])
    async def run():
        child=await asyncio.create_subprocess_exec("python","-c",f"raise SystemExit({code})",stdout=asyncio.subprocess.PIPE)
        with patch.object(asyncio,"create_subprocess_exec",return_value=child),patch.object(app,"_build_workbook",return_value=False):
            await app.run_search_in_background(files.name,query,"protein",1,str(files))
    asyncio.run(run())
    assert state["status"]==("completed" if graph else "failed")
    assert state["error"] and query not in caplog.text
    assert quota(uid)["searches_remaining"]==3


@pytest.mark.parametrize("cancel",[True,False])
def test_stop_reaps_child_and_releases(files,monkeypatch,cancel):
    uid=account()
    store.set_search_owner(files.name,uid)
    s = app.searches[files.name]=dict(search_id=files.name,query="fixture",query_type="protein",
        status="queued",created_at=store._iso(),owner_user_id=uid,export_dir=str(files),export_files=[])
    monkeypatch.setattr(app,"STALL_POLL_SECONDS",0.05)
    monkeypatch.setattr(app,"_is_stalled",lambda *args:not cancel)
    async def run():
        child=await asyncio.create_subprocess_exec("python","-c","import time;time.sleep(60)",stdout=asyncio.subprocess.PIPE)
        with patch.object(asyncio,"create_subprocess_exec",return_value=child):
            job=asyncio.create_task(app.run_search_in_background(files.name,"fixture","protein",1,str(files)))
            if cancel:
                await asyncio.sleep(0.03)
                job.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await job
            else:
                await asyncio.wait_for(job,5)
            assert child.returncode is not None
    asyncio.run(run())
    assert s["status"]=="failed" and quota(uid)["searches_reserved"]==0


def test_credit_refund_and_statement(monkeypatch):
    uid=account()
    monkeypatch.setattr(app._billing.auth,"current_user_optional",lambda r:store.get_user_by_id(uid))
    first,second=single(uid),single(uid)
    for payment in [first,second]:
        billing.activate_for_payment(payment)
    assert asyncio.run(routes_billing.usage(None))["payments"][0]["access_status"]=="credit"
    refund=dict(id="refund-"+second["id"],payment_id=second["id"],amount=4900,currency="INR")
    store.record_refund(refund)
    store.record_refund(refund)
    report=asyncio.run(routes_billing.usage(None))
    assert report["entitlement"]["plan"]=="free" and report["entitlement"]["paid_searches_remaining"]==1
    assert report["payments"][0]["refunded_paise"]==4900
    assert report["payments"][0]["status"]=="refunded"
    assert report["payments"][0]["plan"]=="single" and report["payments"][0]["searches"]==1


def _run(uid, completed=True):
    sid=uuid4().hex
    store.set_search_owner(sid,uid)
    store.finalize_search(sid,completed)
    return sid


def _left(uid):
    ent=quota(uid)
    assert ent["searches_remaining"]==ent["free_searches_remaining"]+ent["paid_searches_remaining"]
    return ent["free_searches_remaining"],ent["paid_searches_remaining"]


def test_renewals_and_no_expiry(monkeypatch):
    from datetime import datetime,timedelta
    uid=account()
    first_end=datetime.fromisoformat(quota(uid)["period_end"])
    assert _left(uid)==(3,0)
    _run(uid)
    for i in (1,2):
        billing.activate_for_payment(single(uid))
        assert _left(uid)==(2,i)
    assert datetime.fromisoformat(quota(uid)["period_end"])==first_end
    # Neither a long absence nor an unused free search stacks free allowances.
    monkeypatch.setattr(store,"_now",lambda:first_end+timedelta(days=65))
    assert _left(uid)==(3,2)
    assert datetime.fromisoformat(quota(uid)["period_end"])==first_end+timedelta(days=90)
    for expected in [(2,2),(1,2),(0,2),(0,1),(0,0)]:
        _run(uid)
        assert _left(uid)==expected
    with pytest.raises(store.SearchQuotaReached):
        store.set_search_owner(uuid4().hex,uid)
    monkeypatch.setattr(store,"_now",lambda:first_end+timedelta(days=91))
    assert _left(uid)==(3,0)


@pytest.mark.parametrize("finish_paid_first",[True,False])
def test_reordered_jobs_preserve_credit(finish_paid_first):
    uid=account()
    store.increment_counters(uid,searches=2)
    billing.activate_for_payment(single(uid))
    earlier,later=uuid4().hex,uuid4().hex
    for sid in (earlier,later):
        store.set_search_owner(sid,uid)
    assert _left(uid)==(0,0)
    if finish_paid_first:
        store.finalize_search(later,True)
        store.finalize_search(earlier,False)
    else:
        store.finalize_search(earlier,False)
        store.finalize_search(later,True)
    assert _left(uid)==(0,1)
    sid=_run(uid)
    store.finalize_search(sid,True)
    assert _left(uid)==(0,0)


@pytest.mark.parametrize("success",[True,False])
def test_paid_reservation_across_renewal(success,monkeypatch):
    from datetime import datetime,timedelta
    from concurrent.futures import ThreadPoolExecutor
    uid=account()
    billing.activate_for_payment(single(uid))
    store.increment_counters(uid,searches=3)
    def attempt(sid):
        try:
            store.set_search_owner(sid,uid)
            return sid
        except store.SearchQuotaReached:
            return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        winners=list(filter(None,pool.map(attempt,[uuid4().hex for _ in range(4)])))
    assert len(winners)==1
    end=datetime.fromisoformat(quota(uid)["period_end"])
    monkeypatch.setattr(store,"_now",lambda:end+timedelta(seconds=1))
    assert _left(uid)==(3,0)
    store.finalize_search(winners[0],success)
    assert _left(uid)==(3,0 if success else 1)


@pytest.mark.parametrize("used",[0,1])
def test_legacy_conversion_and_queue(used):
    uid=account()
    stale=store.set_plan(uid,"single",0,"active","old-"+str(uid),4900)
    store.increment_counters(uid,searches=used,analyst=2)
    store.record_subscription(uid,"single","queued","queued-"+str(uid),4900,0)
    for _ in range(2):
        billing.entitlement_for(stale)
        assert _left(uid)==(3,2-used)
        assert quota(uid)["analyst_remaining"]==5+3+5
    assert len(store.db.query_all("SELECT id FROM subscriptions WHERE user_id=?",(uid,)))==2


def test_refund_reserved_does_not_replace_with_other_credit():
    uid=account()
    store.increment_counters(uid,searches=3)
    first=single(uid)
    billing.activate_for_payment(first)
    billing.activate_for_payment(single(uid))
    sid=uuid4().hex
    store.set_search_owner(sid,uid)
    store.record_refund(dict(id=uuid4().hex,payment_id=first["id"],amount=4900,currency="INR"))
    assert _left(uid)==(0,1)  # refund while running does not hold the other credit
    store.finalize_search(sid,True)
    assert _left(uid)==(0,1)
    assert quota(uid)["analyst_remaining"]==10


def test_unused_ai_and_partial_refund_during_renewal(monkeypatch):
    from datetime import datetime,timedelta
    uid=account()
    store.increment_counters(uid,analyst=5)
    payment=single(uid)
    billing.activate_for_payment(payment)
    store.increment_counters(uid,analyst=2)
    end=datetime.fromisoformat(quota(uid)["period_end"])
    monkeypatch.setattr(store,"_now",lambda:end+timedelta(seconds=1))
    assert quota(uid)["analyst_remaining"]==8
    for amount in (100,4800):
        store.record_refund(dict(id=uuid4().hex,payment_id=payment["id"],amount=amount,currency="INR"))
        assert quota(uid)["analyst_remaining"]==(8 if amount==100 else 5)
        assert _left(uid)==(3,1 if amount==100 else 0)
