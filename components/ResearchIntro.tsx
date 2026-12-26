import Molecule, { type Geometry } from './Molecule';

// Acetylsalicylic acid (PubChem CID 2244), CC(=O)Oc1ccccc1C(=O)O.
// RDKit EmbedMolecule seed 2244, explicit H, MMFF optimized. Illustration only.
const aspirin: Geometry = {
  atoms: [
    ['C',3.353,-.35,.236],['C',1.94,.024,.57],['O',1.52,.184,1.709],['O',1.223,.166,-.611],
    ['C',-.122,.472,-.389],['C',-.475,1.822,-.502],['C',-1.8,2.212,-.315],['C',-2.771,1.256,-.027],
    ['C',-2.42,-.094,.066],['C',-1.09,-.506,-.124],['C',-.828,-1.965,-.033],['O',-1.648,-2.804,.299],
    ['O',.413,-2.339,-.387],['H',3.918,-.495,1.161],['H',3.823,.453,-.338],['H',3.366,-1.286,-.328],
    ['H',.282,2.569,-.725],['H',-2.074,3.262,-.39],['H',-3.805,1.558,.124],['H',-3.195,-.827,.285],['H',.391,-3.314,-.28]
  ],
  bonds: [[0,1,1],[1,2,2],[1,3,1],[3,4,1],[4,5,2],[5,6,1],[6,7,2],[7,8,1],[8,9,2],[9,10,1],
    [10,11,2],[10,12,1],[9,4,1],[0,13,1],[0,14,1],[0,15,1],[5,16,1],[6,17,1],[7,18,1],[8,19,1],[12,20,1]]
};

const paths: Record<string,string> = {
  Explore: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM16 8l-2.6 5.4L8 16l2.6-5.4Z',
  'Find molecules':'M3 8l6-3.5L15 8v7l-6 3.5L3 15Zm3 1.5L9 8m3 6-3 1.5M15 8l5-3m-5 10 5 3M9 4.5V2',
  'Build QSAR dataset':'M3 4h18v16H3zM3 9h18M3 14h18M10 9v11',
  'Explore pathways':'M9 5a3 3 0 1 1-6 0 3 3 0 0 1 6 0Zm12 6a3 3 0 1 1-6 0 3 3 0 0 1 6 0ZM10 19a3 3 0 1 1-6 0 3 3 0 0 1 6 0ZM9 6.5l6 3M9 17l6.5-4.5M6 8l1 8',
  'Find patents':'M5 2h9l5 5v5M5 2v20h7M14 2v6h5M8 11h4M8 15h2m9 1a3 3 0 1 1-6 0 3 3 0 0 1 6 0Zm-1 2 4 4',
  analyst:'M11 3c0 6-3 9-9 9 6 0 9 3 9 9 0-6 3-9 9-9-6 0-9-3-9-9Zm8-2v6m-3-3h6',
  settings:'M3 7h4m4 0h10M3 17h10m4 0h4M11 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0zm6 10a2 2 0 1 1-4 0 2 2 0 1 1 4 0z',
  chart:'M3 3v18h18M6 16l5-6 4 3 6-8',
};

export function TaskIcon({ name }: { name: string }) {
  return <svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]}/></svg>;
}

const hints: Record<string,string> = {
  Explore: 'Search compounds, proteins and pathways. Follow the evidence behind each connection.',
  'Find molecules': 'Start with a protein name or ChEMBL target ID. Verify the species before comparing assays.',
  'Build QSAR dataset': 'Start with a compound or target. Compare compatible assays and review excluded rows.',
  'Explore pathways': 'Trace mapped identifiers and direct pathway links. This lookup does not calculate enrichment.',
  'Find patents': 'Start with a compound or publication number. Check the original document for relevance.',
};

export default function ResearchIntro({task}:{task:string}) {
  return <header className="researchIntro">
    <div className="introCopy">
      <p className="workspaceLabel">InSilicoFusion Chemistry</p>
      <h1>What are you <em>investigating?</em></h1>
      <p className="taskHint" aria-live="polite" key={task}>{hints[task]}</p>
    </div>
    <div className="modelStage">
      <svg className="orbits" viewBox="0 0 580 300" aria-hidden="true" fill="none" stroke="currentColor">
        <ellipse cx="290" cy="150" rx="252" ry="84" transform="rotate(-19 290 150)"/>
        <ellipse cx="290" cy="150" rx="216" ry="126" transform="rotate(23 290 150)" strokeDasharray="3 6"/>
        <circle cx="290" cy="150" r="143" strokeOpacity=".5"/>
        <path d="M84 47h10m-5-5v10m402 151h10m-5-5v10M135 247h10m-5-5v10" strokeWidth="1.5"/>
      </svg>
      <Molecule example model={aspirin}/>
    </div>
  </header>;
}
