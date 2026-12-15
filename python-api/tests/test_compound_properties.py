"""The hidden properties sidecar written by enrichment.

The Overview compound cards read `.compound_properties.json` next to the
export CSVs. The file must stay hidden so it is not offered as a download.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[2] / "api"
sys.path.insert(0, str(API_DIR))

import enrich_exports  # noqa: E402


class CompoundPropertiesSidecar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        enrich_exports.set_export_dir(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_writes_hidden_json_with_values_and_lipinski_count(self):
        nodes = {
            "COMPOUND:C1": {
                "name": "Atrazine",
                "smiles": "CCNc1nc(Cl)nc(NC(C)C)n1",
                "formula": "C8H14ClN5",
                "molecular_weight": "215.68",
                "_enriched_xlogp": "2.6",
                "_enriched_tpsa": "62.7",
                "_enriched_hbd": "2",
                "_enriched_hba": "6",
                "_enriched_rotbonds": "4",
                "_pubchem_cid": "2256",
            }
        }
        path = enrich_exports.write_compound_properties(nodes)
        self.assertIsNotNone(path)
        self.assertEqual(Path(path).name, ".compound_properties.json")
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
        row = saved["COMPOUND:C1"]
        self.assertEqual(row["xlogp"], "2.6")
        self.assertEqual(row["tpsa"], "62.7")
        self.assertEqual(row["rotatable_bonds"], "4")
        self.assertEqual(row["pubchem_cid"], "2256")
        self.assertEqual(row["lipinski_violations"], "0")

    def test_missing_properties_are_left_out(self):
        nodes = {"COMPOUND:C2": {"name": "No data compound"}}
        path = enrich_exports.write_compound_properties(nodes)
        self.assertIsNone(path)


if __name__ == "__main__":
    unittest.main()
