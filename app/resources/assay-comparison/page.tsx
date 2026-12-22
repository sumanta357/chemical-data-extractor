import ReadingPage from '@/components/ReadingPage';

export const metadata = {
  title: 'Compare protein assay measurements and export evidence | InSilicoFusion',
  description: 'Use a human EGFR example to check assay IDs, units, bounds, cell responses and citations before building a shortlist or QSAR cohort.',
};

export default function AssayGuide() {
  return <ReadingPage guide title="Compare assay measurements">
    <p>Two rows both say IC50. One could describe a binding assay and the other a change in cell viability. Sorting by the smallest displayed number would hide two separate problems, the units and the biological question.</p>
    <h2>Choose one protein and organism</h2>
    <p>For a public example, inspect the <a href="https://www.ebi.ac.uk/chembl/explore/target/CHEMBL203">ChEMBL EGFR target</a> and its human <a href="https://www.uniprot.org/uniprotkb/P00533/entry">UniProt entry P00533</a>. In the <a href="/">workspace</a>, choose <strong>Find molecules</strong>, use Protein and enter CHEMBL203. Starting a run uses a search allowance. Check the organism, target components and any variant named in the source protocol.</p>
    <p>In <strong>Evidence</strong>, start with one exact target, species, assay ID, assay type, format and endpoint. Look at the source record for the construct, substrate and experimental conditions. If a field is missing, keep the row for review and leave it out of a direct comparison.</p>
    <h2>Work through four measurements</h2>
    <p>These are invented numbers for a unit exercise. They are not measured EGFR results. Assume the first three rows use different compounds in the same binding assay.</p>
    <div className="rounded-lg border border-line px-4">
      {[
        ['A · IC50 = 0.25 µM', 'Multiply by 1,000 to get 250 nM. Keep 0.25 µM and its equality sign alongside the converted number.'],
        ['B · IC50 = 80 nM', 'Compare 80 with 250. B has a lower reported IC50 in this assay. That alone says nothing about clinical benefit.'],
        ['C · IC50 < 100 nM', 'Keep the less-than sign. The underlying value could be 60 or 90 nM. You cannot order C relative to B.'],
        ['D · Cell viability IC50 = 40 nM', 'Keep this functional result separate. A response in cells cannot identify which protein produced the effect.'],
      ].map(([label, reason]) => <div key={label} className="border-b border-line py-4 last:border-0">
        <strong>{label}</strong><p>{reason}</p>
      </div>)}
    </div>
    <p>Converting compatible concentration units preserves the endpoint. It cannot convert IC50 into Ki or Kd. Do not convert percent inhibition to a concentration. Review <a href="https://chembl.gitbook.io/chembl-interface-documentation/frequently-asked-questions/chembl-data-questions">ChEMBL’s assay classifications and standardization rules</a> when the original publication and the table use different labels.</p>
    <h2>Save a defensible selection</h2>
    <ol>
      <li>Check the records you intend to cite. Switch to <strong>Selected only</strong> to catch rows hidden by filters. Confirm source IDs, original qualifiers and citations before downloading selected rows.</li>
      <li>For a private shortlist, record why you kept or excluded each assay. The saved workbook reflects the last save and can include your notes. Review it before sharing.</li>
      <li>For <strong>Build QSAR dataset</strong>, check each structure, separate salts and stereoisomers, and inspect repeated structures and exclusions in the manifest. Use comparable exact measurements for the numeric cohort.</li>
    </ol>
    <aside><strong>Before sending a file</strong><br />Reopen it and match a row back to its source by compound, assay and measurement ID where available. Check the row count and unit. If you need the complete network, choose the <a href="/resources/#excel">full research workbook</a> instead.</aside>
  </ReadingPage>;
}
