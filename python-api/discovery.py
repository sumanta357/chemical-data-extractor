"""Run-scoped structure analysis. No structure is sent to external providers."""
import csv
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import re
import requests
from fastapi import HTTPException
from rdkit import Chem, DataStructs, rdBase
from rdkit.Chem import AllChem, Crippen, Descriptors, Lipinski, rdFingerprintGenerator, rdMolDescriptors
from rdkit.Chem.Draw import rdMolDraw2D
from rdkit.Chem.FilterCatalog import FilterCatalog, FilterCatalogParams

FP = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
FILTERS = FilterCatalog(FilterCatalogParams.FilterCatalogs.BRENK)
ESTER = Chem.MolFromSmarts('[CX3](=O)[OX2][#6]')
ACID = Chem.MolFromSmarts('[CX3](=O)[O;H1,-1]')


def properties(m):
    mass = Descriptors.MolWt(m)
    logp = Crippen.MolLogP(m)
    hbd, hba = Lipinski.NumHDonors(m), Lipinski.NumHAcceptors(m)
    psa, rot = rdMolDescriptors.CalcTPSA(m), Lipinski.NumRotatableBonds(m)
    single = len(Chem.GetMolFrags(m)) == 1
    valid = single and all(a.GetAtomicNum() in {1,5,6,7,8,9,14,15,16,17,35,53} for a in m.GetAtoms())
    rules = [k for k,b in [('MW > 500',mass>500),('cLogP > 5',logp>5),
                            ('HBD > 5',hbd>5),('HBA > 10',hba>10)] if b]
    return dict(formula=rdMolDescriptors.CalcMolFormula(m), mw=round(mass,2), logp=round(logp,2),
                psa=round(psa,2), rot=rot, hbd=hbd, hba=hba, flags=rules, eligible=valid,
                veber=rot<=10 and psa<=140,
                logbb=round(.152*logp-.0148*psa+.139,2),
                esters=len(m.GetSubstructMatches(ESTER)),
                biliary=('above' if mass>=475 else 'below') if m.HasSubstructMatch(ACID) else None,
                alerts=sorted(set(hit.GetDescription() for hit in FILTERS.GetMatches(m))))


def records(folder, name):
    f=folder/name
    if f.is_symlink() or not f.is_file():
        raise HTTPException(410,'Graph files expired or unavailable')
    with f.open(encoding='utf-8-sig', newline='') as stream:
        yield from csv.DictReader(stream)


def supported_molecule(smiles, max_atoms=100, max_length=500):
    if not smiles or len(smiles)>max_length:
        return None
    with rdBase.BlockLogs():
        params=Chem.SmilesParserParams()
        params.parseName=False
        m=Chem.MolFromSmiles(smiles,params)
    if not m or not 0<m.GetNumAtoms()<=max_atoms or any(a.GetAtomicNum()==0 for a in m.GetAtoms()):
        return None
    return m


def compound_detail(smiles, three_d):
    """Render the recorded molecule only, independent of the comparison set."""
    # One 2D drawing is much cheaper than a bulk comparison or a conformer.
    mol=supported_molecule(smiles, max_atoms=250, max_length=2000)
    if mol is None:
        raise HTTPException(422, "Missing, invalid or unsupported SMILES. Single views allow up to 250 atoms and 2,000 characters.")
    canonical=Chem.MolToSmiles(mol, isomericSmiles=True)
    if three_d:
        return conformer(canonical)
    return dict(smiles=canonical, svg=svg(canonical), **properties(mol))


def analyze(folder):
    compounds, fps, ids, labels, skipped = {}, [], {}, {}, 0
    organisms={}
    capped=0
    for row in records(folder,'nodes.csv'):
        uid=row.get('uid:ID','')
        organisms[uid]=row.get('organism') or 'Organism missing'
        labels[uid]=(row.get('name') or uid)
        if not uid.startswith('COMPOUND:') and 'Compound' not in row.get(':LABEL',''):
            continue
        smi=(row.get('smiles') or '').strip()
        m=supported_molecule(smi)
        if m is None:
            skipped+=1
            continue
        key=Chem.MolToSmiles(m)
        if key not in compounds:
            if len(compounds)>=40:
                capped+=1
                continue
            idx=len(compounds)
            compounds[key]=dict(id=idx,name=labels[uid],smiles=key,sources=[],aliases=[],**properties(m))
            fps.append(FP.GetFingerprint(m))
        compounds[key]['sources'].append(uid)
        for alias in [labels[uid],*re.split(r'[;|]',row.get('synonyms') or '')]:
            if alias.strip() and alias.strip() not in compounds[key]['aliases']:
                compounds[key]['aliases'].append(alias.strip())
        ids[uid]=compounds[key]['id']
    rows=list(compounds.values())
    for i,entry in enumerate(rows):
        entry['similarities']=[round(x,4) for x in DataStructs.BulkTanimotoSimilarity(fps[i],fps)]
    # Preserve each source-to-target link before limiting the run-wide Targets view.
    targets=defaultdict(lambda: defaultdict(set))
    for compound in rows:
        compound['direct_targets']=[]
    for edge in records(folder,'edges.csv'):
        a,b=edge.get(':START_ID',''),edge.get(':END_ID','')
        if b in ids: a,b=b,a
        if a not in ids or not b.startswith(('PROTEIN:','TARGET:','GENE:')): continue
        targets[b][ids[a]].add((a, (edge.get(':TYPE') or '').strip()))
    for uid, linked in sorted(targets.items()):
        for i, links in linked.items():
            rows[i]['direct_targets'].append(dict(
                uid=uid, name=labels.get(uid,uid), organism=organisms.get(uid),
                links=[dict(source=source,relation=relation) for source,relation in sorted(links)]))
    ranking=[dict(uid=k,name=labels.get(k,k),organism=organisms.get(k),ids=sorted(v)) for k,v in
             sorted(targets.items(),key=lambda p:(-len(p[1]),p[0]))]
    return dict(compounds=rows,skipped=skipped+capped,capped=capped,partial=bool(capped),targets=ranking[:100],rdkit=rdBase.rdkitVersion)


@lru_cache(maxsize=12)
def cached(folder, nodes, edges):
    return analyze(folder)


def study(state,root):
    d=Path(state.get('export_dir') or '.').resolve()
    if state.get('status')!='completed' or root.resolve() not in d.parents:
        raise HTTPException(409,'Complete a search first')
    paths=[d/'nodes.csv',d/'edges.csv']
    if any(p.is_symlink() or not p.is_file() for p in paths): raise HTTPException(410,'Run files unavailable')
    return identify(cached(d,*(p.stat().st_mtime_ns for p in paths)),state.get('query',''))


def identify(data, query):
    """Keep alternate labels after deduplication. Never substitute a namesake for a reference."""
    term=query.strip().casefold()
    rows=data['compounds']
    matches=[c for c in rows if term in {s.casefold() for s in c['aliases']}]
    if term in ('aspirin','acetylsalicylic acid','chembl25'):
        # PubChem CID 2244. Check the actual structure rather than trusting names.
        valid=[c for c in rows if Chem.MolToInchiKey(Chem.MolFromSmiles(c['smiles']))=='BSYNRYMUTXBXSQ-UHFFFAOYSA-N']
        if not valid:
            return dict(data, warning='Aspirin reference structure absent. Inspect all alternatives.')
        best=valid[0]
        return dict(data,reference=best.get("id"),compounds=[dict(c,name='Aspirin' if c is best else
            ('Different structure · '+c['formula'] if c in matches else c['name'])) for c in rows])
    if len(matches)==1:
        return dict(data,compounds=[dict(c,name=query) if c is matches[0] else c for c in rows])
    return data


@lru_cache(maxsize=64)
def conformer(smiles):
    mol=Chem.MolFromSmiles(smiles)
    if len(Chem.GetMolFrags(mol))!=1 or mol.GetNumHeavyAtoms()>70:
        raise HTTPException(422,'Choose a single component with at most 70 heavy atoms')
    m=Chem.AddHs(mol)
    params=AllChem.ETKDGv3()
    params.randomSeed=42
    params.maxIterations=30
    params.numThreads=1
    if AllChem.EmbedMolecule(m,params)<0:
        raise HTTPException(422,'Conformer could not be generated')
    conf=m.GetConformer()
    return dict(atoms=[[a.GetSymbol(),*[round(x,4) for x in conf.GetAtomPosition(a.GetIdx())]]
                       for a in m.GetAtoms()],
                bonds=[[b.GetBeginAtomIdx(),b.GetEndAtomIdx(),b.GetBondTypeAsDouble()] for b in m.GetBonds()])


def svg(smiles):
    drawer=rdMolDraw2D.MolDraw2DSVG(560,320)
    drawer.drawOptions().clearBackground=False
    rdMolDraw2D.PrepareAndDrawMolecule(drawer,Chem.MolFromSmiles(smiles))
    drawer.FinishDrawing()
    return drawer.GetDrawingText()


@lru_cache(maxsize=64)
def papers(query, day):
    term=' '.join(re.findall(r'[\w-]+',query))[:140]
    if not term: raise HTTPException(422,'No searchable terms')
    try:
        response=requests.get('https://www.ebi.ac.uk/europepmc/webservices/rest/search',
            params={'query':'TITLE_ABS:"'+term+'"','format':'json','pageSize':15,'resultType':'lite'},timeout=(5,18))
        response.raise_for_status()
        hits=response.json()['resultList']['result']
    except (requests.RequestException,ValueError,KeyError) as exc:
        raise HTTPException(502,'Europe PMC unavailable. Retry later.') from exc
    return [dict(title=r.get('title'),authors=r.get('authorString',''),year=r.get('pubYear',''),
                 journal=r.get('journalTitle',''),doi=r.get('doi',''),pmid=r.get('pmid',''),
                 link='https://europepmc.org/article/'+r['source']+'/'+r['id'])
            for r in hits if r.get('title') and r.get('source') and r.get('id')]
