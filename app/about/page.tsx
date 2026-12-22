import ReadingPage from '@/components/ReadingPage';

export const metadata = {
  title: 'About Chemical Data Extractor | InSilicoFusion',
  description: 'Learn who operates the chemistry workspace, how evidence is collected and what a result can support.',
};

export default function About() {
  return <ReadingPage title="About Chemical Data Extractor">
    <p>InSilicoFusion operates this chemistry workspace for researchers who want to trace a compound, protein or measurement back to its source. Sumanta built the tool to bring records from several scientific databases into a single search and export workflow.</p>
    <h2>How a result is assembled</h2>
    <p>A search starts from a name or identifier. We follow links between records, keep source IDs and show available measurements alongside the graph. For example, a protein search can find a compound through a neighbouring protein. Check the specific assay before attributing that compound’s activity to the original target.</p>
    <p>ChEMBL and BindingDB provide activity records, PubChem provides compound information, and UniProt and Reactome help put proteins and pathways in context. Which sources return data depends on the query and availability. A timeout, a search limit and an empty response have different meanings.</p>
    <h2>How to use the evidence</h2>
    <p>Use the <a href="/resources/">research guides</a> to check identity, compare like assays and keep a record of exclusions. Verify the original paper and the source’s reuse terms before publication or commercial redistribution. The source databases and authors retain their own attribution and licensing requirements.</p>
    <p>Structure screens and AI summaries can suggest questions to investigate. They cannot establish safety, clinical benefit or a right to use a patented invention. This is a research tool. It does not provide medical or legal advice.</p>
    <h2>Questions or corrections</h2>
    <p><a href="/contact/">Contact InSilicoFusion</a> about a broken source link, a misleading label or your account. See our <a href="/privacy/">Privacy Policy</a> before sending research information.</p>
  </ReadingPage>;
}
