import ReadingPage from '@/components/ReadingPage';

export const metadata = {
  title: 'Trace an aspirin record from ligand to target | InSilicoFusion',
  description: 'Check a structure against a public record, follow direct and indirect links and interpret partial coverage in Chemical Data Extractor.',
};

export default function CompoundGuide() {
  return <ReadingPage guide title="Trace an aspirin record">
    <p>Suppose a colleague sends a graph linking aspirin to a pathway. Can you cite it as evidence that aspirin binds every protein on that pathway? Follow one branch of the graph to find out what the records actually show.</p>
    <aside><strong>Read along without a search.</strong> The example uses the public <a href="https://www.ebi.ac.uk/chembl/explore/compound/CHEMBL25">ChEMBL aspirin record</a>. Starting a new run in the workspace requires an account and uses a search allowance. The records you retrieve can change.</aside>

    <h2>1. Start with the right molecule</h2>
    <p>In <a href="/">Search</a>, choose <strong>Ligand</strong> and enter <strong>Aspirin</strong>. Compare any choices with ChEMBL ID <strong>CHEMBL25</strong> and the structure in <a href="https://pubchem.ncbi.nlm.nih.gov/compound/2244">PubChem CID 2244</a>. Check that the acetyl group is present. Salicylic acid is a different compound even though the names and structures are related.</p>
    <p>Use the source ID to resolve a name collision. For other molecules, also check charge, disconnected salt components and stereochemistry. If the structure is missing or the identity service fails, record that uncertainty or retry the identity check before spending a search.</p>

    <h2>2. Read a two-hop path one edge at a time</h2>
    <p>Choose two hops under <strong>Advanced</strong> and run the search. In <strong>Network</strong>, start at the identified compound. Record the relationship type and the ID at the other end of the edge. Repeat for the next edge.</p>
    <aside><strong>Illustrative path</strong><br />Compound → protein → pathway<br />The second link may show pathway membership. It supplies no measurement of the compound against another protein in that pathway.</aside>
    <p>Open <strong>Pathways</strong> and check the organism and mapped ID. Look up a Reactome accession to inspect the event. Keep unmatched identifiers in your notes. A pathway link alone cannot tell you whether an input set is statistically overrepresented. See <a href="https://reactome.org/userguide/analysis">Reactome’s analysis guide</a> for that distinction.</p>

    <h2>3. Check the evidence behind the link</h2>
    <ol>
      <li>Open <strong>Evidence</strong> and match the exact compound and target IDs. Find the assay, organism and original citation. If a different molecule appears, trace its own path first.</li>
      <li>In <strong>Structures</strong>, pick the reference by ID. Check its direct associations in the report. A similar structure, a generated 3D conformer or a screening flag cannot establish binding.</li>
      <li>Read <strong>Run details</strong>. The structure view retains up to 40 distinct supported structures. A structure missing there can still have measurements in Evidence.</li>
    </ol>

    <h2>4. Write down the limit of your conclusion</h2>
    <p>If the graph shows a link but the assay source timed out, describe the association and say the measurement could not be checked. A completed lookup with zero records supports a narrower statement about that source and those settings. Neither result establishes inactivity.</p>
    <p>Save source IDs, the relationship, retrieval time and coverage with the run receipt. A file checksum helps detect a changed file. A later query can return new records even when your original file is intact.</p>
    <p><a href="/resources/assay-comparison/">Next, decide which assay measurements can be compared</a>.</p>
  </ReadingPage>;
}
