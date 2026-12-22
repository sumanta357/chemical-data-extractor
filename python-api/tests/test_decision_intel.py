"""Decision intelligence endpoints and computation, against real export CSVs.

decision.py is deliberately offline: every verdict is computed from the
nodes.csv / edges.csv a search already produced. These tests therefore run it
against a small synthetic graph with known answers — a potent compound tied to
an old patent, a weak one tied to a recent one — rather than mocking a
network, because the failure mode being guarded against is a wrong verdict,
not a failed request.
"""

import os
import tempfile

_TEST_DIR = tempfile.mkdtemp(prefix="scigraph_decision_test_")
os.environ["BILLING_DB"] = str(os.path.join(_TEST_DIR, "billing.db"))
os.environ["SEARCH_DB"] = str(os.path.join(_TEST_DIR, "search.db"))
os.environ["EXPORTS_DIR"] = str(os.path.join(_TEST_DIR, "exports"))
os.environ["WORKSPACE_DIR"] = str(os.path.join(_TEST_DIR, "workspace"))
os.environ["REQUIRE_AUTH"] = "1"

import csv
import json
import sqlite3
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as engine_app  # noqa: E402
import decision  # noqa: E402
from support import AUTH_HEADERS, SupabaseStub  # noqa: E402


NODES_CSV = """uid:ID,name,:LABEL,canonical_id,synonyms,cross_references,smiles,formula,molecular_weight,bioactivity_summary
COMPOUND:CHEMBL111,Dartacitinib,Entity;Compound,CHEMBL111,,ChEMBL:CHEMBL111;INCHIKEY:ABCDEFGHABCDEFGH-OOOOOO,CCOc1cc2nccc(O)c2cc1,CCOc1,244.29,
COMPOUND:CHEMBL222,Failtolinib,Entity;Compound,CHEMBL222,,ChEMBL:CHEMBL222,CCN1CCN(CC1)c2ccccc2,CCN1,178.24,
PATENT:US5444444-1995,Old compound patent,Entity;Patent,US5444444,,ChEMBL:,,,,US5444444 (1995)
PATENT:WO202411111,Fresh PCT filing,Entity;Patent,WO202411111,,ChEMBL:,,,,WO2024/111111
STRUCTURE:1ABX,Dartacitinib complex,Entity;Structure,1ABX,,ChEMBL:,,,,
"""

EDGES_CSV = """:START_ID,:END_ID,:TYPE,activity_type,activity_value,units,pchembl_value
COMPOUND:CHEMBL111,TARGET:EGFR,BINDS,IC50,2.1,nM,8.68
COMPOUND:CHEMBL111,TARGET:EGFR,INHIBITS,IC50,3.3,nM,8.48
COMPOUND:CHEMBL111,STRUCTURE:1ABX,HAS_STRUCTURE,,9.1,,
COMPOUND:CHEMBL222,TARGET:EGFR,BINDS,IC50,3100,nM,5.51
COMPOUND:CHEMBL111,PATENT:US5444444-1995,PATENTED_IN,,,
COMPOUND:CHEMBL222,PATENT:US5444444-1995,PATENTED_IN,,,
COMPOUND:CHEMBL222,PATENT:WO202411111,PATENTED_IN,,,
"""


class DecisionMath(unittest.TestCase):
    """The verdicts themselves, on a graph with known answers."""

    def setUp(self):
        self.nodes = list(__import__("csv").DictReader(NODES_CSV.splitlines()))
        self.edges = list(__import__("csv").DictReader(EDGES_CSV.splitlines()))

    def test_overall_counts_without_pooled_grade(self):
        result = decision.feasibility_verdict(self.nodes, self.edges)
        self.assertIsNone(result["grade"])
        self.assertEqual(result["affinity_datapoints"], 3)
        self.assertEqual(result["scored_compounds"], 2)

    def test_no_per_compound_letter_grades(self):
        result = decision.feasibility_verdict(self.nodes, self.edges)
        by_name = {c["name"]: c for c in result["compounds"]}
        self.assertIsNone(by_name["Dartacitinib"]["grade"])
        self.assertIsNone(by_name["Failtolinib"]["grade"])
        self.assertEqual(by_name["Dartacitinib"]["datapoints"], 2)

    def test_assay_context_and_counts(self):
        from evidence import measurement
        a = {":START_ID":"COMPOUND:C", ":END_ID":"TARGET:X", ":TYPE":"MEASURED_ACTIVITY",
             "assay_type":"B", "assay_format":"single protein", "organism":"Human",
             "assay_organism":"Human", "assay_id":"A", "activity_type":"Ki",
             "activity_value":"1", "units":"nM", "standard_relation":"=",
             "source":"Fixture", "activity_id":"ACT1"}
        same = dict(a, activity_value="10")
        self.assertEqual(decision.feasibility_verdict([], [a, same])["median_pchembl"], 8.5)
        b = dict(a, activity_type="IC50", assay_format="cell-based", assay_type="F",
                 activity_value="10000", assay_id="B")
        c = dict(b, **{":END_ID":"TARGET:Y"}, organism="Mouse", activity_value="100000", assay_id="C")
        d = dict(a, **{":START_ID":"COMPOUND:D"}, standard_relation=">", activity_value="20")
        result = decision.feasibility_verdict([], [a,b,c,d])
        self.assertEqual((result["bounds_only"],result["scored_compounds"]), (1,1))
        self.assertIsNone(result["median_pchembl"])
        self.assertIsNone(result["compounds"][0]["selectivity_gap"])
        self.assertIsNone(result["compounds"][0]["potency_score"])
        self.assertIsNone(next(x for x in result["targets"] if x["uid"]=="TARGET:X")["median"])
        self.assertEqual(measurement(a,{},1)["Source"], "Fixture activity ACT1")
        self.assertIn("Unknown provider",measurement(dict(a,source=""),{},1)["Source"])
        many = [a]*73
        counts = decision.feasibility_verdict([],many)
        self.assertEqual((counts["affinity_datapoints"],counts["evidence_count"]), (73,1))
        shown = decision.moa_storyboard([],many,"fixture")
        self.assertEqual((shown["activity_count"],len(shown["potency_edges"]),shown["targets"][0]["count"]), (73,12,73))
        mixed = decision.feasibility_verdict([], [a,dict(a,source="Other"),dict(a,assay_id="")])
        self.assertEqual((mixed["evidence_count"],mixed["missing_assay_ids"]), (2,1))
        self.assertIsNone(mixed["median_pchembl"])

    def test_no_affinity_data_degrades_honestly(self):
        # Without a pChEMBL and without units a raw number cannot be placed on
        # the potency scale, so it must not be graded.
        edges = [dict(e, pchembl_value="", units="") for e in self.edges]
        result = decision.feasibility_verdict(self.nodes, edges)
        self.assertIsNone(result["grade"])
        self.assertIn("No quantitative affinity", result["note"])

    def test_nanomolar_ic50_is_converted_to_pchembl(self):
        """Connectors such as BindingDB report nM without a pChEMBL value, and
        the raw measurement used to be graded as if it were one: 19,490,000 nM
        displayed as potency 19490000 and grade A. It is 1.9e-2 M, pChEMBL 1.7."""
        edges = list(
            csv.DictReader(
                """:START_ID,:END_ID,:TYPE,activity_type,activity_value,units,pchembl_value
COMPOUND:CHEMBL111,TARGET:EGFR,INHIBITS,IC50,19490000,nM,
COMPOUND:CHEMBL222,TARGET:EGFR,INHIBITS,IC50,2.1,nM,
""".splitlines()
            )
        )
        result = decision.feasibility_verdict(self.nodes, edges)
        by_uid = {c["uid"]: c for c in result["compounds"]}
        self.assertAlmostEqual(
            by_uid["COMPOUND:CHEMBL111"]["potency_score"], 1.71, places=2
        )
        self.assertIsNone(by_uid["COMPOUND:CHEMBL111"]["grade"])
        self.assertAlmostEqual(
            by_uid["COMPOUND:CHEMBL222"]["potency_score"], 8.68, places=2
        )
        self.assertIsNone(by_uid["COMPOUND:CHEMBL222"]["grade"])
        self.assertIsNone(result["median_pchembl"])

    def test_units_are_honoured_for_micromolar_and_log_values(self):
        edges = list(
            csv.DictReader(
                """:START_ID,:END_ID,:TYPE,activity_type,activity_value,units,pchembl_value
COMPOUND:CHEMBL111,TARGET:EGFR,BINDS,IC50,1.5,uM,
COMPOUND:CHEMBL222,TARGET:EGFR,BINDS,pKi,7.4,,
""".splitlines()
            )
        )
        result = decision.feasibility_verdict(self.nodes, edges)
        by_uid = {c["uid"]: c for c in result["compounds"]}
        self.assertAlmostEqual(
            by_uid["COMPOUND:CHEMBL111"]["potency_score"], 5.82, places=2
        )
        self.assertAlmostEqual(
            by_uid["COMPOUND:CHEMBL222"]["potency_score"], 7.4, places=2
        )

    def test_raw_value_in_the_pchembl_column_is_not_trusted(self):
        edges = [
            dict(
                self.edges[0],
                pchembl_value="19490000",
                activity_value="19490000",
                units="nM",
            )
        ]
        result = decision.feasibility_verdict(self.nodes, edges)
        self.assertAlmostEqual(result["median_pchembl"], 1.71, places=2)
        self.assertIsNone(result["compounds"][0]["grade"])

    def test_moa_reads_activities_without_a_recorded_pchembl(self):
        edges = list(
            csv.DictReader(
                """:START_ID,:END_ID,:TYPE,activity_type,activity_value,units,pchembl_value
COMPOUND:CHEMBL111,TARGET:EGFR,INHIBITS,IC50,2.1,nM,
""".splitlines()
            )
        )
        result = decision.moa_storyboard(self.nodes, edges, "kinase y")
        self.assertEqual(result["targets"][0]["name"], "TARGET:EGFR")
        self.assertAlmostEqual(result["targets"][0]["example"]["pchembl"], 8.68, places=2)

    def test_document_age_never_decides_legal_status(self):
        for year in (2039,2042,2098):
            result = decision.ip_status(self.nodes, self.edges, now_year=year)
            self.assertEqual(result["status"],"documents_found")
            self.assertIn("unknown",result["reason"])
            self.assertNotIn("lapsed",result["reason"])

    def test_future_publication_years_are_not_parsed(self):
        # A year after the current calendar date cannot be a publication year;
        # the parser must ignore it rather than back a verdict on it.
        self.assertIsNone(decision._patent_year("PATENT:WO2999111"))

    def test_no_patents_is_insufficient_data_not_green(self):
        # Zero records is the most common outcome of a name lookup and the most
        # dangerous answer to dress in green: it must never read as
        # freedom to operate.
        nodes = [n for n in self.nodes if "Entity;Patent" not in n[":LABEL"]]
        edges = [e for e in self.edges if e[":TYPE"] != "PATENTED_IN"]
        result = decision.ip_status(nodes, edges, now_year=2095)
        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["patents"], [])
        self.assertIn("not evidence that no patent exists", result["reason"])
        self.assertIn("not an FTO opinion", result["scope"])
        self.assertTrue(result["assessed_at"])

    def test_patent_search_link_is_not_a_patent(self):
        """The connector's fallback entity is a link, not a document."""
        search_link = {
            "uid:ID": "PATENTSEARCH:abc12345",
            "name": "Patent Search: kinase y",
            ":LABEL": "Entity;Patent",
            "canonical_id": "SEARCH:kinase y",
        }

        # A search that found only the link has no patent evidence at all.
        nodes = [n for n in self.nodes if "Entity;Patent" not in n[":LABEL"]]
        verdict = decision.ip_status(nodes + [search_link], [], now_year=2026)
        self.assertEqual(verdict["status"], "insufficient_data")
        self.assertEqual(verdict["patents"], [])

        # The link must not be listed alongside real documents either.
        register = decision.patent_register(list(self.nodes) + [search_link], self.edges)
        self.assertNotIn(
            "PATENTSEARCH:abc12345", {p["uid"] for p in register["patents"]}
        )
        self.assertEqual(register["patent_count"], 2)

    def test_japanese_era_series_documents_are_patents(self):
        """JP Showa (S) and Reiwa (R) numbers are real publications. S was not
        in the series list, so five 1980s JP patents were counted as prior art
        but dropped from the register, making the two counts disagree."""
        for number in ("JP-S5534457-A", "JP-S60188338-A", "JP-R123456-A"):
            with self.subTest(number=number):
                row = {
                    "uid:ID": f"PATENT:{number}",
                    "name": f"JP Patent {number}",
                    ":LABEL": "Entity;Patent",
                    "canonical_id": number,
                }
                register = decision.patent_register([row], [])
                self.assertEqual([p["number"] for p in register["patents"]], [number])

    def test_enum_serialised_cross_refs_still_resolve(self):
        """Older exports wrote `DatabaseSource.PUBCHEM:2244`; those saved
        searches must still resolve their PubChem CID for the vendor link."""
        rows = [
            {
                "uid:ID": "COMPOUND:BSYNRYMUTXBXSQ-UHFFFAOYSA-N",
                "name": "2-acetyloxybenzoic acid",
                "canonical_id": "BSYNRYMUTXBXSQ-UHFFFAOYSA-N",
                "cross_references": "DatabaseSource.PUBCHEM:2244|DatabaseSource.OTHER:BSYNRYMUTXBXSQ-UHFFFAOYSA-N",
                "smiles": "CC(=O)OC1=CC=CC=C1C(=O)O",
            }
        ]
        compound = decision.vendor_sourcing(rows)["compounds"][0]
        self.assertEqual(compound["identifier"], "2244")
        self.assertEqual(compound["identifier_kind"], "pubchem_cid")
        self.assertTrue(compound["vendors_url"].endswith("2244#section=Chemical-Vendors"))

    def test_us_series_documents_are_still_patents(self):
        """Reissues, designs, plant patents, SIRs and defensive publications put
        a letter series after the office code. They are real documents and used
        to be silently dropped by the number filter."""
        documents = [
            ("USRE45123E1", "Reissue of US5444444"),
            ("USD123456S1", "Design for a tablet"),
            ("USPP12345P2", "Plant patent for a rose"),
            ("USH1234H1", "Statutory invention registration"),
            ("UST123456I4", "Defensive publication"),
        ]
        nodes = [n for n in self.nodes if "Entity;Patent" not in n[":LABEL"]]
        for number, name in documents:
            with self.subTest(number=number):
                row = {
                    "uid:ID": f"PATENT:{number}",
                    "name": name,
                    ":LABEL": "Entity;Patent",
                    "canonical_id": number,
                }
                register = decision.patent_register(nodes + [row], [])
                self.assertEqual(
                    [p["number"] for p in register["patents"]], [number],
                    f"{number} is a real document and was dropped",
                )
                verdict = decision.ip_status(nodes + [row], [], now_year=2026)
                self.assertNotEqual(verdict["status"], "insufficient_data")

    def test_a_search_link_with_a_year_is_not_a_patent(self):
        """Widening the series must not readmit the link rows: only the known
        series letters count, so query text is never a publication number."""
        link = {
            "uid:ID": "PATENT:PATENTSEARCH:egfr2024",
            "name": "Patent Search: EGFR 2024",
            ":LABEL": "Entity;Patent",
            "canonical_id": "EGFR2024",
        }
        nodes = [n for n in self.nodes if "Entity;Patent" not in n[":LABEL"]]
        self.assertEqual(decision.patent_register(nodes + [link], [])["patents"], [])
        self.assertEqual(
            decision.ip_status(nodes + [link], [], now_year=2026)["status"],
            "insufficient_data",
        )

    def test_dark_literature_counts_overlap(self):
        result = decision.dark_literature(self.nodes, self.edges)
        # US5444444 links two compounds; WO2099111 links one.
        self.assertEqual(result["patent_count"], 2)
        self.assertEqual(result["compounds_with_patents"], 2)
        self.assertEqual(result["overlap_signals"], 1)  # US5444444 has 2 compounds
        self.assertEqual(result["compounds"][0]["name"], "Failtolinib")  # 2 patents
        self.assertIn("prior art", result["reading"])

    def test_dark_literature_does_not_call_one_compounds_portfolio_overlap(self):
        """One compound linked to many patents is coverage, not shared prior art.
        The reading used to claim records were linked to multiple compounds."""
        edges = [e for e in self.edges if e[":START_ID"] == "COMPOUND:CHEMBL222"]
        result = decision.dark_literature(self.nodes, edges)
        self.assertEqual(result["compounds_with_patents"], 1)
        self.assertEqual(result["overlap_signals"], 0)
        self.assertIn("not detected", result["reading"])
        self.assertNotIn("more than one compound from this query —", result["reading"])

    def test_dark_literature_quiet_when_no_overlap(self):
        edges = [e for e in self.edges if e[":START_ID"] != "COMPOUND:CHEMBL222"]
        result = decision.dark_literature(self.nodes, edges)
        self.assertEqual(result["overlap_signals"], 0)
        self.assertIn("not detected", result["reading"])

    def test_moa_collects_structures_and_targets(self):
        result = decision.moa_storyboard(self.nodes, self.edges, "kinase y")
        self.assertEqual(result["structures"][0]["pdb_id"], "1ABX")
        self.assertEqual(result["targets"][0]["name"], "TARGET:EGFR")
        self.assertEqual(result["publications"], 0)
        self.assertEqual(result["patents"], 3)  # all three PATENTED_IN edges

    def test_vendors_resolve_identifiers(self):
        result = decision.vendor_sourcing(self.nodes)
        by_name = {c["name"]: c for c in result["compounds"]}
        dart = by_name["Dartacitinib"]
        self.assertTrue(dart["vendors_url"].startswith("https://pubchem.ncbi.nlm.nih.gov/"))
        self.assertEqual(dart["identifier"], "ABCDEFGHABCDEFGH-OOOOOO")
        self.assertEqual(dart["identifier_kind"], "inchikey")
        self.assertTrue(dart["vendors_url"].endswith("query=ABCDEFGHABCDEFGH-OOOOOO"))
        self.assertEqual(by_name["Failtolinib"]["identifier"], "CHEMBL222")

    def test_vendors_parse_pipe_separated_export_refs(self):
        # Exports join cross_references with "|" (scigraph.export_to_csv). The
        # old parser split on ";" only, so the identifier became the whole
        # "ChEMBL:CHEMBL25|PUBCHEM:2244" string and the vendor link matched
        # nothing in PubChem — the broken links this guards against.
        rows = [
            {
                "uid:ID": "COMPOUND:CHEMBL25",
                "name": "Aspirin",
                "canonical_id": "CHEMBL25",
                "cross_references": "ChEMBL:CHEMBL25|PUBCHEM:2244",
                "smiles": "CC(=O)Oc1ccccc1C(=O)O",
            },
            {
                "uid:ID": "COMPOUND:CHEMBL111",
                "name": "Dartacitinib",
                "canonical_id": "CHEMBL111",
                "cross_references": "ChEMBL:CHEMBL111|PDB:1ABX|INCHIKEY:ABCDEFGHABCDEFGH-OOOOOO",
                "smiles": "CCOc1cc2nccc(O)c2cc1",
            },
        ]
        by_name = {c["name"]: c for c in decision.vendor_sourcing(rows)["compounds"]}

        aspirin = by_name["Aspirin"]
        self.assertEqual(aspirin["identifier"], "2244")
        self.assertEqual(aspirin["identifier_kind"], "pubchem_cid")
        self.assertEqual(
            aspirin["vendors_url"],
            "https://pubchem.ncbi.nlm.nih.gov/compound/2244#section=Chemical-Vendors",
        )

        dart = by_name["Dartacitinib"]
        self.assertEqual(dart["identifier"], "ABCDEFGHABCDEFGH-OOOOOO")
        self.assertEqual(dart["identifier_kind"], "inchikey")
        self.assertNotIn("|", dart["vendors_url"])
        self.assertNotIn("CHEMBL", dart["vendors_url"])

    def test_decision_intel_rejects_outside_dirs(self):
        self.assertIsNone(decision.decision_intel("/etc", "q"))
        self.assertIsNone(decision.decision_intel("", "q"))

    def test_explicit_exports_root_is_honoured(self):
        """The Next.js reader keeps its exports outside the FastAPI app's
        EXPORTS_DIR. Passing its root explicitly must both accept that
        directory and still refuse anything outside it."""
        with TemporaryDirectory(dir=engine_app.EXPORTS_DIR) as tmp:
            (Path(tmp) / "nodes.csv").write_text(NODES_CSV, encoding="utf-8")
            (Path(tmp) / "edges.csv").write_text(EDGES_CSV, encoding="utf-8")
            bundle = decision.decision_intel(
                tmp, "kinase y", exports_root=str(engine_app.EXPORTS_DIR)
            )
            self.assertIsNotNone(bundle)
            self.assertIsNone(bundle["feasibility"]["grade"])
            self.assertIsNone(
                decision.decision_intel(
                    "/etc", "q", exports_root=str(engine_app.EXPORTS_DIR)
                )
            )


class DecisionEndpoint(unittest.TestCase):
    """The endpoint wiring: auth, 404s, and the real JSON envelope."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        # Export directories must live under the app's EXPORTS_DIR: the
        # endpoint refuses any export_dir outside it, exactly as it should.
        # The app's value is authoritative — another suite may have imported
        # it first with its own environment.
        search_dir = Path(engine_app.EXPORTS_DIR) / "ab12cd34"
        search_dir.mkdir(parents=True, exist_ok=True)
        (search_dir / "nodes.csv").write_text(NODES_CSV, encoding="utf-8")
        (search_dir / "edges.csv").write_text(EDGES_CSV, encoding="utf-8")
        self.search_dir = str(search_dir)

        db = Path(self.tmp.name) / "searches.db"
        self._orig_db = engine_app.SEARCH_DB
        engine_app.SEARCH_DB = db
        engine_app._init_db()

        # Identity is stubbed exactly as the other suites do: a bearer token
        # the stub recognises, resolving to a real billing account row, which
        # then owns the search under test.
        self.stub = SupabaseStub().install(self)
        self.account = self.stub.account()
        self.client = TestClient(engine_app.app, headers=AUTH_HEADERS)

        engine_app.searches.clear()
        engine_app.searches["ab12cd34"] = {
            "search_id": "ab12cd34",
            "query": "kinase y scaffold z",
            "status": "completed",
            "export_dir": self.search_dir,
            "export_files": [],
            "owner_user_id": self.account["id"],
        }

    def tearDown(self):
        engine_app.searches.clear()
        engine_app.SEARCH_DB = self._orig_db
        self.tmp.cleanup()

    def test_physchem_sidecar_reaches_the_compound_cards(self):
        props = Path(self.search_dir) / ".compound_properties.json"
        props.write_text(
            json.dumps(
                {
                    "COMPOUND:CHEMBL111": {
                        "xlogp": "2.1",
                        "tpsa": "58.2",
                        "hbd": "1",
                        "hba": "3",
                        "rotatable_bonds": "2",
                        "lipinski_violations": "0",
                    }
                }
            ),
            encoding="utf-8",
        )
        self.addCleanup(lambda: props.unlink(missing_ok=True))
        res = self.client.get("/api/search/ab12cd34/decision-intel")
        self.assertEqual(res.status_code, 200)
        dart = next(
            c
            for c in res.json()["feasibility"]["compounds"]
            if c["name"] == "Dartacitinib"
        )
        self.assertEqual(dart["physchem"]["xlogp"], "2.1")
        self.assertEqual(dart["physchem"]["tpsa"], "58.2")

    def test_returns_full_bundle(self):
        res = self.client.get("/api/search/ab12cd34/decision-intel")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["search_id"], "ab12cd34")
        self.assertIsNone(body["feasibility"]["grade"])
        self.assertEqual(body["ip"]["status"], "documents_found")
        self.assertIn("dark_literature", body)
        self.assertIn("vendors", body)
        # Toxicity is real data now, not a limitation note: this fixture graph
        # has no Toxicity nodes, so the block is empty and says why.
        self.assertEqual(body["toxicity"]["statement_count"], 0)
        self.assertEqual(body["toxicity"]["compounds"], [])
        self.assertIn("not evidence of safety", body["toxicity"]["caveat"])
        self.assertIn("Predicted toxicity", "".join(body["not_assessed"]))

    def test_owner_scoped_like_every_other_search_endpoint(self):
        anon = TestClient(engine_app.app)
        res = anon.get("/api/search/ab12cd34/decision-intel")
        self.assertEqual(res.status_code, 404)

    def test_unknown_search_404(self):
        res = self.client.get("/api/search/00000000/decision-intel")
        self.assertEqual(res.status_code, 404)

    def test_missing_export_dir_404(self):
        engine_app.searches["ab12cd34"]["export_dir"] = str(
            Path(engine_app.EXPORTS_DIR) / "gone"
        )
        res = self.client.get("/api/search/ab12cd34/decision-intel")
        self.assertEqual(res.status_code, 404)

    def test_export_dir_outside_exports_is_refused(self):
        engine_app.searches["ab12cd34"]["export_dir"] = self.tmp.name
        res = self.client.get("/api/search/ab12cd34/decision-intel")
        self.assertEqual(res.status_code, 404)

    def test_target_and_pchembl_query_params_scope_the_bundle(self):
        res = self.client.get(
            "/api/search/ab12cd34/decision-intel",
            params={"target": "TARGET:EGFR", "min_pchembl": 6},
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["filter"]["target"], "TARGET:EGFR")
        self.assertEqual(body["filter"]["min_pchembl"], 6.0)
        # Failtolinib (5.51) is below the minimum; Dartacitinib stays.
        self.assertEqual(body["scope"]["compounds_total"], 2)
        self.assertEqual(body["scope"]["compounds_shown"], 1)
        self.assertEqual(
            [c["name"] for c in body["feasibility"]["compounds"]], ["Dartacitinib"]
        )
        # WO202411111 belongs to Failtolinib only, so it leaves the scope.
        self.assertEqual(body["scope"]["patent_uids"], ["PATENT:US5444444-1995"])
        self.assertEqual(body["dark_literature"]["patent_count"], 1)
        # Target options carry counts for the picker.
        egfr = next(t for t in body["targets"] if t["uid"] == "TARGET:EGFR")
        self.assertEqual(egfr["name"], "EGFR")
        self.assertEqual(egfr["affinity_count"], 3)
        self.assertEqual(egfr["compound_count"], 2)

    def test_unknown_target_falls_back_to_all_targets(self):
        res = self.client.get(
            "/api/search/ab12cd34/decision-intel",
            params={"target": "TARGET:NOPE"},
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertIsNone(body["filter"]["target"])
        self.assertEqual(body["scope"]["compounds_shown"], 2)


class TargetFilters(unittest.TestCase):
    """Per-target grades, assay de-duplication and scope counting."""

    NODES = """uid:ID,name,:LABEL,canonical_id,synonyms,cross_references,smiles,formula,molecular_weight,bioactivity_summary
COMPOUND:CHEMBL111,Dartacitinib,Entity;Compound,CHEMBL111,,ChEMBL:CHEMBL111|PUBCHEM:12345,CCOc1cc2nccc(O)c2cc1,C17H21N5O,327.4,
COMPOUND:CHEMBL222,Failtolinib,Entity;Compound,CHEMBL222,,ChEMBL:CHEMBL222|PUBCHEM:67890,CCN1CCNCC1,C10H14N2,178.2,
TARGET:EGFR,EGFR,Entity;Target,EGFR,,,,,,
TARGET:JAK1,JAK1,Entity;Target,JAK1,,,,,,
PATENT:US5444444-1995,Old compound patent,Entity;Patent,US5444444,,ChEMBL:,,,,US5444444 (1995)
"""

    EDGES = """:START_ID,:END_ID,:TYPE,confidence,activity_type,activity_value,units,pchembl_value,mechanism_of_action,assay_id
COMPOUND:CHEMBL111,TARGET:EGFR,INHIBITS,0.9,IC50,2.1,nM,8.68,,CHEMBL_A1
COMPOUND:CHEMBL111,TARGET:EGFR,INHIBITS,0.9,IC50,2.1,nM,8.68,Mirror row,CHEMBL_A1
COMPOUND:CHEMBL111,TARGET:JAK1,BINDS,0.9,Ki,10,nM,8.0,,CHEMBL_A3
COMPOUND:CHEMBL222,TARGET:EGFR,INHIBITS,0.9,IC50,3100,nM,5.51,,CHEMBL_A4
COMPOUND:CHEMBL111,PATENT:US5444444-1995,PATENTED_IN,1.0,,,,,,, 
COMPOUND:CHEMBL222,PATENT:US5444444-1995,PATENTED_IN,1.0,,,,,,,
"""

    def setUp(self):
        self.nodes = list(csv.DictReader(self.NODES.splitlines()))
        self.edges = list(csv.DictReader(self.EDGES.splitlines()))

    def test_incomplete_context_does_not_support_selectivity(self):
        result = decision.feasibility_verdict(self.nodes, self.edges)
        dart = next(c for c in result["compounds"] if c["name"] == "Dartacitinib")
        by_target = {t["name"]: t for t in dart["targets"]}
        self.assertIsNone(by_target["EGFR"]["grade"])
        self.assertIsNone(by_target["EGFR"]["median"])
        self.assertEqual(by_target["JAK1"]["median"], 8.0)
        self.assertIsNone(dart["selectivity_gap"])
        self.assertEqual(dart["target_count"], 2)

    def test_mirror_rows_do_not_inflate_evidence(self):
        # Two rows share CHEMBL_A1: one assay, counted once.
        result = decision.feasibility_verdict(self.nodes, self.edges)
        dart = next(c for c in result["compounds"] if c["name"] == "Dartacitinib")
        egfr = next(t for t in dart["targets"] if t["name"] == "EGFR")
        self.assertEqual(egfr["datapoints"], 2)
        self.assertEqual(egfr["evidence_count"], 1)

    def test_binding_and_functional_are_reported_separately(self):
        result = decision.feasibility_verdict(self.nodes, self.edges)
        dart = next(c for c in result["compounds"] if c["name"] == "Dartacitinib")
        self.assertIsNone(dart["families"]["functional"]["median"])
        self.assertEqual(dart["families"]["functional"]["n"], 2)
        self.assertEqual(dart["families"]["binding"]["median"], 8.0)
        self.assertEqual(dart["families"]["binding"]["n"], 1)

    def test_target_scope_keeps_only_that_targets_compounds(self):
        result = decision.feasibility_verdict(
            self.nodes, self.edges, target="TARGET:JAK1"
        )
        self.assertEqual(result["scored_compounds"], 1)
        self.assertEqual(result["compounds"][0]["name"], "Dartacitinib")
        self.assertEqual(result["targets"][0]["name"], "JAK1")
        self.assertIsNone(result["grade"])

    def test_min_pchembl_drops_weak_compounds_and_keeps_counts(self):
        result = decision.feasibility_verdict(self.nodes, self.edges, min_pchembl=6.0)
        self.assertEqual(result["scored_compounds"], 1)
        self.assertEqual(result["compounds"][0]["name"], "Dartacitinib")
        self.assertEqual(result["affinity_datapoints"], 3)  # mirror rows still in data

    def test_target_options_rank_by_affinity_evidence(self):
        options = decision.target_options(self.nodes, self.edges)
        self.assertEqual([o["uid"] for o in options], ["TARGET:EGFR", "TARGET:JAK1"])
        self.assertEqual(options[0]["compound_count"], 2)
        self.assertEqual(options[1]["compound_count"], 1)

    def test_compound_payload_carries_structure_link(self):
        result = decision.feasibility_verdict(self.nodes, self.edges)
        dart = next(c for c in result["compounds"] if c["name"] == "Dartacitinib")
        self.assertEqual(dart["pubchem_cid"], "12345")
        self.assertIn("12345/PNG", dart["pubchem_image"])
        self.assertIn("CHEMBL111", dart["chembl_url"])
        self.assertEqual(dart["formula"], "C17H21N5O")
        # No sidecar means no invented physical properties.
        self.assertEqual(dart["physchem"]["xlogp"], "")

    def test_compound_payload_carries_physchem_from_sidecar(self):
        props = {
            "COMPOUND:CHEMBL111": {
                "xlogp": "2.3",
                "tpsa": "61.4",
                "hbd": "1",
                "hba": "4",
                "rotatable_bonds": "3",
                "lipinski_violations": "0",
            }
        }
        result = decision.feasibility_verdict(
            self.nodes, self.edges, properties=props
        )
        by_name = {c["name"]: c for c in result["compounds"]}
        dart = by_name["Dartacitinib"]["physchem"]
        self.assertEqual(dart["xlogp"], "2.3")
        self.assertEqual(dart["tpsa"], "61.4")
        self.assertEqual(dart["rotatable_bonds"], "3")
        self.assertEqual(dart["lipinski_violations"], "0")
        # A compound with no sidecar row keeps empty fields.
        self.assertEqual(by_name["Failtolinib"]["physchem"]["xlogp"], "")

    def test_lipinski_violations_are_computed_when_not_saved(self):
        props = {
            "COMPOUND:CHEMBL111": {
                "xlogp": "6.1",
                "hbd": "6",
                "hba": "11",
            }
        }
        result = decision.feasibility_verdict(
            self.nodes, self.edges, properties=props
        )
        dart = next(c for c in result["compounds"] if c["name"] == "Dartacitinib")
        # MW 327.4 is under 500; the other three rules are violated.
        self.assertEqual(dart["physchem"]["lipinski_violations"], "3")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
