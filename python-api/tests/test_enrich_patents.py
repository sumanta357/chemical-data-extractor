#!/usr/bin/env python3
"""Patent data must reach the downloaded Excel workbook.

The patents exist in the graph as PATENT: nodes joined by PATENTED_IN edges,
but the enrichment workbook had no Patents sheet and no patent column, so a
user who downloaded the Excel saw no patent information at all. These tests
build the workbook from a small fixture and read it back with openpyxl, which
is what the user actually opens.

Run:  cd python-api && python3 -m pytest tests/test_enrich_patents.py -q
"""

import sys
import unittest
from pathlib import Path

_MODULE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_MODULE_DIR.parent / "api"))

import enrich_exports  # noqa: E402
import openpyxl  # noqa: E402


NODES = {
    "COMPOUND:CHEMBL111": {
        "uid:ID": "COMPOUND:CHEMBL111",
        "name": "Dartacitinib",
        ":LABEL": "Entity;Compound",
        "canonical_id": "CHEMBL111",
        "smiles": "CCO",
    },
    "COMPOUND:CHEMBL222": {
        "uid:ID": "COMPOUND:CHEMBL222",
        "name": "Failtolinib",
        ":LABEL": "Entity;Compound",
        "canonical_id": "CHEMBL222",
        "smiles": "CCN",
    },
    "PATENT:US5444444": {
        "uid:ID": "PATENT:US5444444",
        "name": "US Patent US5444444 (Dartacitinib)",
        ":LABEL": "Entity;Patent",
        "canonical_id": "US5444444",
        "patent_number": "US5444444",
        "patent_type": "US Patent",
        "synonyms": "US5444444 (1995)",
        "source": "PubChem Patent XRef",
        "google_patents_url": "https://patents.google.com/patent/US5444444",
    },
    "PATENT:WO202411111": {
        "uid:ID": "PATENT:WO202411111",
        "name": "WO Patent WO202411111 (Failtolinib)",
        ":LABEL": "Entity;Patent",
        "canonical_id": "WO202411111",
        "patent_number": "WO202411111",
        "patent_type": "WO Patent",
        "synonyms": "WO2024/111111",
    },
}

EDGES = [
    {
        ":START_ID": "COMPOUND:CHEMBL111",
        ":END_ID": "PATENT:US5444444",
        ":TYPE": "PATENTED_IN",
    },
    {
        ":START_ID": "COMPOUND:CHEMBL222",
        ":END_ID": "PATENT:US5444444",
        ":TYPE": "PATENTED_IN",
    },
    {
        ":START_ID": "COMPOUND:CHEMBL222",
        ":END_ID": "PATENT:WO202411111",
        ":TYPE": "PATENTED_IN",
    },
]


def build_workbook():
    """Write the sheets the pipeline writes, then read the file back."""
    wb = openpyxl.Workbook()
    del wb["Sheet"]
    patents, by_compound = enrich_exports.patent_records(NODES, EDGES)
    enrich_exports.write_summary_sheet(
        wb, 2, 2, 0, 0, 0, len(patents), 0, 0, 0.5
    )
    enrich_exports.write_compounds_sheet(wb, NODES, NODES, by_compound)
    enrich_exports.write_publications_sheet(wb, {})
    enrich_exports.write_patents_sheet(wb, patents)
    enrich_exports.write_pdb_sheet(wb, NODES, EDGES)
    enrich_exports.write_relations_sheet(wb, NODES, EDGES)
    return wb, patents


class PatentRecords(unittest.TestCase):
    def setUp(self):
        self.patents, self.by_compound = enrich_exports.patent_records(NODES, EDGES)

    def test_every_patent_node_becomes_a_record(self):
        numbers = {p["number"] for p in self.patents}
        self.assertEqual(numbers, {"US5444444", "WO202411111"})

    def test_year_is_read_from_the_node(self):
        by_number = {p["number"]: p for p in self.patents}
        self.assertEqual(by_number["US5444444"]["year"], "1995")
        self.assertEqual(by_number["WO202411111"]["year"], "2024")

    def test_compounds_come_from_the_patented_in_edges(self):
        by_number = {p["number"]: p for p in self.patents}
        self.assertEqual(
            by_number["US5444444"]["compounds"],
            ["Dartacitinib", "Failtolinib"],
        )
        self.assertEqual(by_number["WO202411111"]["compounds"], ["Failtolinib"])

    def test_compound_map_lists_its_patents(self):
        self.assertEqual(
            sorted(self.by_compound["COMPOUND:CHEMBL222"]),
            ["US5444444", "WO202411111"],
        )
        self.assertEqual(self.by_compound["COMPOUND:CHEMBL111"], ["US5444444"])

    def test_link_is_always_usable(self):
        for patent in self.patents:
            self.assertTrue(
                patent["link"].startswith("https://patents.google.com/patent/"),
                patent,
            )


class WorkbookSheets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wb, _ = build_workbook()
        cls.wb = wb

    def test_patents_sheet_exists_with_headers_and_rows(self):
        ws = self.wb["Patents"]
        headers = [c.value for c in ws[1]]
        self.assertEqual(headers[0], "Patent Number")
        self.assertIn("Google Patents Link", headers)
        self.assertEqual(ws.max_row, 3)  # header + two patents

    def test_patents_sheet_names_the_covered_compounds(self):
        ws = self.wb["Patents"]
        rows = {
            row[0].value: [c.value for c in row]
            for row in ws.iter_rows(min_row=2)
        }
        self.assertIn("Dartacitinib", rows["US5444444"][5])
        self.assertIn("Failtolinib", rows["US5444444"][5])
        self.assertEqual(rows["US5444444"][2], "1995")

    def test_compounds_sheet_has_a_patents_column(self):
        ws = self.wb["Compounds"]
        headers = [c.value for c in ws[1]]
        self.assertIn("Patents", headers)
        col = headers.index("Patents") + 1
        by_name = {ws.cell(row=r, column=1).value: ws.cell(row=r, column=col).value
                   for r in range(2, ws.max_row + 1)}
        self.assertIn("US5444444", by_name["Dartacitinib"])
        self.assertIn("WO202411111", by_name["Failtolinib"])

    def test_relations_sheet_carries_the_patent_number(self):
        ws = self.wb["All Relations"]
        headers = [c.value for c in ws[1]]
        self.assertIn("Patent Number", headers)
        col = headers.index("Patent Number") + 1
        values = {ws.cell(row=r, column=col).value for r in range(2, ws.max_row + 1)}
        self.assertIn("US5444444", values)
        self.assertIn("WO202411111", values)

    def test_summary_reports_the_patent_count(self):
        ws = self.wb["Summary"]
        stats = {
            ws.cell(row=r, column=1).value: ws.cell(row=r, column=2).value
            for r in range(1, ws.max_row + 1)
        }
        self.assertEqual(stats.get("Patents"), "2")
        self.assertIn(
            "Patents —",
            "\n".join(
                str(ws.cell(row=r, column=1).value)
                for r in range(1, ws.max_row + 1)
            ),
        )

    def test_sheet_order_keeps_patents_next_to_publications(self):
        names = self.wb.sheetnames
        self.assertLess(names.index("Publications"), names.index("Patents"))
        self.assertLess(names.index("Patents"), names.index("PDB Structures"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main(verbosity=2)
