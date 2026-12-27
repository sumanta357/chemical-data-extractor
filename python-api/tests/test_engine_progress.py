"""No network. Preserve type, coverage and progress across a mixed graph."""
import asyncio
import json
from unittest.mock import AsyncMock, Mock

import app
import evidence
import enrich_exports
import scigraph as sg


def test_typed_frontier_and_compact_skips(capsys):
    calls = []
    class Fake:
        NAME = "ChEMBL"
        async def search(self, session, q, kind):
            calls.append((q, kind))
            if len(calls) > 1:
                return [], []
            nodes = []
            for code, category in [("CHEMBL123", sg.EntityType.COMPOUND), ("CHEMBL321", sg.EntityType.TARGET)]:
                e = sg.Entity(uid=code, entity_type=category, preferred_name=code, canonical_id=code)
                e.add_cross_ref(sg.DatabaseSource.CHEMBL, code)
                nodes.append(e)
            return nodes, []
    registry = [Fake()] + [Mock(NAME=f"Extra{i}") for i in range(110)]
    resolver = sg.EntityResolver(sg.UniversalIDTranslator())
    runner = sg.RecursiveGraphExpander(registry, resolver, max_hops=2)
    asyncio.run(runner.expand("CHEMBL2095182", "protein"))
    assert calls == [("CHEMBL2095182", "protein"), ("CHEMBL123", "ligand"), ("CHEMBL321", "protein")]
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) < 45 and not any("Active Connectors" in line for line in lines)
    assert any("via 1 connectors" in line for line in lines)
    public = app._clean_status({"log": lines})["log"]
    assert sum("110 sources not queried" in line for line in public) == 3
    assert not any("Extra109" in line for line in public)
    coverage = evidence.coverage({"log": lines})
    assert "Hop 2 · query 2 · Extra109 | not queried" in coverage
    assert sum(line.endswith("| not queried") for line in coverage) == 330
    assert "ChEMBL" not in sg.QueryRouter.route("BSYNRYMUTXBXSQ-UHFFFAOYSA-N")


def test_paging_distinguishes_cap_unavailable_wrong_identity(monkeypatch):
    target = {"target_chembl_id":"CHEMBL2095182", "pref_name":"Tubulin"}
    page = {"activities":[dict(molecule_chembl_id="CHEMBL1", activity_id=1)],
            "page_meta":{"next":"more", "offset":0, "total_count":2}}
    for limit, second, reason in [
        ("1", None, "limit 1 reached"),
        ("2", None, "unavailable"),
        ("2", page, "inconsistent"),
        ("2", {"activities":[{"molecule_chembl_id":"CHEMBL2","target_chembl_id":"CHEMBL3"}]}, "inconsistent"),
        ("2", {"activities":[{"molecule_chembl_id":"CHEMBL1","activity_id":2}],
               "page_meta":{"next":None,"total_count":2,"offset":1}}, None),
    ]:
        monkeypatch.setenv("CHEMBL_ACTIVITY_LIMIT",limit)
        c = sg.ChEMBLConnector(None,None)
        c._safe_get = AsyncMock(side_effect=[target, page, second])
        _, edges = asyncio.run(c.search(None, "CHEMBL2095182", "protein"))
        assert [e.attributes["measurement_key"] for e in edges] == (["1"] if reason else ["1","2"])
        assert edges[0].attributes["activity_value"] == ""
        if reason:
            assert reason in c.coverage_status and "partial" in c.coverage_status
        else:
            assert c.coverage_status is None
        assert c._safe_get.await_count == (2 if limit=="1" else 3)
    c._safe_get = AsyncMock(return_value={"molecule_chembl_id":"CHEMBL99"})
    assert asyncio.run(c.search(None,"CHEMBL1","ligand")) == ([],[])
    assert "/molecule/CHEMBL1.json" in c._safe_get.await_args.args[1]


def test_progress_is_visible_without_premature_success(capsys, monkeypatch):
    state = {}
    app._update_progress(state, "[Progress] Compound properties · 150/200 processed")
    assert state["progress"] == "Compound properties · 150/200 processed"
    app._update_progress(state, "[OK] Pipeline finished successfully!")
    assert "preparing workbook" in state["progress"]
    nodes = {str(i): {":LABEL":"Compound", "smiles":"CCO", "canonical_id":str(i)} for i in range(32)}
    monkeypatch.setattr(enrich_exports, "_pubchem_cid_properties", lambda cid: {"mw":str(cid)})
    result = enrich_exports.enrich_compounds(nodes, [])
    assert list(result) == list(nodes)
    assert "[Progress] Excel · compounds 32/32" in capsys.readouterr().out


def test_bounded_enrichment_preserves_rows(monkeypatch,capsys):
    active = peak = 0
    class Response:
        status = 200
        async def __aenter__(self):
            nonlocal active, peak
            active += 1
            peak = max(peak,active)
            await asyncio.sleep(0.01)
            return self
        async def __aexit__(self,*exc):
            nonlocal active
            active -= 1
        async def text(self):
            return json.dumps({"pref_name":"New name"})
    monkeypatch.setenv("LOCAL_ASSAY_PROPERTIES","0")
    monkeypatch.setattr(sg.aiohttp.ClientSession, "get", lambda *args, **kwargs: Response())
    monkeypatch.setattr(sg.TokenBucketRateLimiter, "acquire", AsyncMock())
    nodes = [sg.Entity(uid=f"COMPOUND:CHEMBL{i}", canonical_id=f"CHEMBL{i}",
                       preferred_name=f"Compound CHEMBL{i}", entity_type=sg.EntityType.COMPOUND)
             for i in range(7)]
    cache = Mock()
    cache.get.return_value = (None,None,None)
    asyncio.run(sg.SMILESEnricher.enrich(nodes,cache))
    assert peak == 3 and active == 0
    assert all(e.preferred_name == "New name" for e in nodes)
    assert "7/7 processed" in capsys.readouterr().out



def test_exact_key_can_reach_new_cid_once(monkeypatch):
    key = "BSYNRYMUTXBXSQ-UHFFFAOYSA-N"
    class Pub:
        NAME="PubChem"
        async def search(self, session, q, kind):
            e=sg.Entity(uid="COMPOUND:"+key, preferred_name="Aspirin", entity_type=sg.EntityType.COMPOUND, canonical_id=key)
            e.add_cross_ref(sg.DatabaseSource.PUBCHEM, "2244")
            return [e],[]
    runner = sg.RecursiveGraphExpander([Pub()], sg.EntityResolver(sg.UniversalIDTranslator()))
    runner.visited_uids.add("COMPOUND:"+key)
    frontier={}
    asyncio.run(runner._expand_query(key,None,"ligand",2,frontier))
    assert list(frontier)==["2244"]
    runner._queried.add(("2244","ligand"))
    frontier.clear()
    asyncio.run(runner._expand_query(key,None,"ligand",2,frontier))
    assert not frontier
    c = sg.PubChemConnector(None,None)
    c._safe_get = AsyncMock(return_value={"PropertyTable":{"Properties":[{"CID":3,"InChIKey":"different"}]}})
    assert asyncio.run(c.search(None,key,"ligand")) == ([],[])
    assert "mismatch" in c.coverage_status


def test_batched_graph_preserves_index_and_export_measurements(tmp_path):
    repo=sg.DuckDBRepository(str(tmp_path/"index.duckdb"))
    try:
        nodes = [sg.Entity(uid=f"COMPOUND:{i}", entity_type=sg.EntityType.COMPOUND, canonical_id=str(i),
                           preferred_name="Test") for i in range(501)]
        for node in nodes:
            node.add_cross_ref(sg.DatabaseSource.PUBCHEM,node.canonical_id)
        edges = [sg.Relation(source_uid=nodes[0].uid,target_uid="TARGET:1",relation_type=sg.RelationType.MEASURED_ACTIVITY,
                             evidence=[],attributes={"measurement_key":str(i)}) for i in range(2)]
        for _ in range(2):
            repo.conn.begin()
            repo.save_entities_bulk(nodes)
            repo.save_relations_bulk(edges)
            repo.conn.commit()
        assert repo.conn.execute("SELECT count(*) FROM entities").fetchone()==(501,)
        assert repo.conn.execute("SELECT count(*) FROM cross_references").fetchone()==(501,)
        saved, = repo.conn.execute("SELECT data FROM relations").fetchall()
        assert json.loads(saved[0])["attributes"]["measurement_key"]=="1"
        assert len(edges)==2
    finally:
        repo.conn.close()


def test_link_only_patent_not_a_record(monkeypatch):
    c = sg.PatentConnector(None,None)
    c._google_patents_cooldown_until = float("inf")
    c._safe_get = AsyncMock(return_value=None)
    items,_ = asyncio.run(c.search(None,"aspirin","ligand"))
    assert len(items)==1 and items[0].uid.startswith("PATENTSEARCH:")
    assert "search link only" in c.coverage_status
