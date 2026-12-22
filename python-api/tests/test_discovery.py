import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import discovery
from rdkit import Chem


class StructureTest(unittest.TestCase):
    def test_aspirin_namesake(self):
        data=dict(compounds=[
            dict(name='aspirin',aliases=['aspirin'],formula='C10H10O3',smiles='CC(=O)Oc1ccccc1C(=O)C'),
            dict(name='2-acetyloxybenzoic acid',aliases=['2-acetyloxybenzoic acid','ASPIRIN'],smiles='CC(=O)Oc1ccccc1C(=O)O')],skipped=0)
        result=discovery.identify(data,'aspirin')
        self.assertEqual(result['compounds'][1]['name'],'Aspirin')
        self.assertNotEqual(result['compounds'][0]['name'],'aspirin')
        self.assertEqual(data['compounds'][0]['name'],'aspirin')

    def test_aspirin(self):
        smiles='CC(=O)Oc1ccccc1C(=O)O'
        props=discovery.properties(Chem.MolFromSmiles(smiles))
        self.assertEqual(props['formula'],'C9H8O4')
        self.assertAlmostEqual(props['mw'],180.16,places=1)
        self.assertEqual((props['hbd'],props['esters'],props['flags']),(1,1,[]))
        self.assertAlmostEqual(props['psa'],63.6,places=1)
        self.assertEqual(len(discovery.conformer(smiles)['atoms']),21)
        self.assertIn('<svg',discovery.svg(smiles))

    def test_report_associations_are_per_structure_before_target_limit(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            (root/'nodes.csv').write_text(
                'uid:ID,name,smiles,organism\n'
                'COMPOUND:A,Example,CCO,\nCOMPOUND:A2,Alias,OCC,\n'
                'COMPOUND:B,Example,CCN,\nCOMPOUND:C,No link,CC,\n'
                'TARGET:X,DDX17,,Homo sapiens\nGENE:X,DDX17,,Mouse\n'
                'TARGET:Z,Estrogen receptor,,\n')
            (root/'edges.csv').write_text(
                ':START_ID,:END_ID,:TYPE\nCOMPOUND:A,TARGET:X,MEASURED_ACTIVITY\n'
                'COMPOUND:A,TARGET:X,MEASURED_ACTIVITY\n'
                'GENE:X,COMPOUND:A,ASSOCIATED_WITH\nCOMPOUND:A2,TARGET:X,ANNOTATED\n'
                'TARGET:Z,COMPOUND:B,MEASURED_ACTIVITY\n'
                'COMPOUND:C,PATHWAY:1,INDIRECT\nPATHWAY:1,TARGET:X,INDIRECT\n'+
                ''.join(f'COMPOUND:A,PROTEIN:{i},RELATED\n' for i in range(101)))
            study=discovery.analyze(root)
            self.assertEqual(len(study['targets']),100)
            a,b,c=[row['direct_targets'] for row in study['compounds']]
            self.assertEqual(len(a),103)
            by_id={t['uid']:t for t in a}
            self.assertEqual(by_id['GENE:X']['organism'],'Mouse')
            self.assertEqual(by_id['TARGET:X']['organism'],'Homo sapiens')
            self.assertEqual(by_id['TARGET:X']['links'],[
                dict(source='COMPOUND:A',relation='MEASURED_ACTIVITY'),
                dict(source='COMPOUND:A2',relation='ANNOTATED')])
            self.assertEqual([t['uid'] for t in b],['TARGET:Z'])
            self.assertEqual(b[0]['organism'],'Organism missing')
            self.assertEqual(c,[])

    def test_similarities_and_assay_boundaries(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            (root/'nodes.csv').write_text('uid:ID,name,smiles\nCOMPOUND:1,a,CCO\nCOMPOUND:2,b,CCN\nCOMPOUND:3,c,OCC\nCOMPOUND:4,d,?\nTARGET:X,Target,\n')
            (root/'edges.csv').write_text(':START_ID,:END_ID,assay_id,units,activity_type,activity_value\nCOMPOUND:1,TARGET:X,A,nM,Ki,10\nCOMPOUND:2,TARGET:X,B,nM,Ki,20\nCOMPOUND:2,TARGET:X,A,nM,Ki,30\n')
            data=discovery.analyze(root)
            self.assertEqual(len(data['compounds']),2)
            self.assertEqual(data['skipped'],1)
            self.assertEqual(data['compounds'][0]['similarities'][0],1)
            self.assertEqual(data['targets'][0]['ids'],[0,1])
