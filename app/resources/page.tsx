import Link from 'next/link';
import { SiteFooter, SiteHeader } from '@/components/SiteChrome';
import Walkthrough from '@/components/Walkthrough';
import { ArrowRightIcon, DownloadIcon } from '@/components/icons';
import { btnPrimary, btnSecondary } from '@/components/ui';

export const metadata = {
  title: 'Chemistry research guides and downloads | InSilicoFusion',
  description: 'Work through a ligand search, compare protein assays, interpret source coverage and choose an Excel export. Includes a captioned demonstration and PDF guides.',
};

const guides = [
  ['User Tutorial', 'User-Tutorial', 'Choose a task and trace a measurement back to its source. Save notes and reopen a run from History.'],
  ['Quick Reference', 'Quick-Reference', 'Keep the search steps, comparison checks and recovery tips beside your results.'],
  ['Export Formats Reference', 'Export-Formats-Reference', 'Choose between the full workbook, private shortlist and QSAR cohort. Match CSV identifiers and check the run record.'],
];

const questions = [
  ['How do I confirm an identity?', 'The recording predates the identity chooser. When prompted, compare the ChEMBL ID, organism, accessions and available structure. Choose once to start the search. Checking identities again is free.'],
  ['What does a plan include?', 'Open Pricing to compare search and AI allowances. A Single Search has no expiry. Time-limited paid plans end after 30 days without automatic renewal.'],
  ['Can I compare two IC50 values?', 'First match the exact target, species, assay ID, class, format and endpoint. Check the original protocol and qualifiers. A shared unit alone is insufficient. Keep bounds such as <10 nM separate from exact values.'],
  ['What if a source is missing?', 'Expand Run details for source coverage. A timeout, an unqueried source and a completed lookup with zero records mean different things. Older runs may have unknown coverage. Check the source and save the run receipt first. A new search uses a credit.'],
  ['How do I keep a run?', 'Open Run details, then Research notebook. Save a private project and notes, and download the JSON run receipt alongside your files. Local exports normally expire after 24 hours and may be removed earlier. History and notes do not preserve the files.'],
  ['What information leaves the workspace?', 'Search sends your query to data providers. Review the prompt and query context before confirming an AI request. Starting the optional Europe PMC lookup sends the search term there. Keep confidential data out of these requests.'],
];

export default function ResourcesPage() {
  return (
    <div className="flex min-h-screen flex-col">
      <SiteHeader current="resources" />
      <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-7 sm:px-6 sm:py-9">
        <p className="eyebrow">Resources</p>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight text-fg sm:text-3xl">
          Research guides and downloads
        </h1>
        <section aria-label="Worked examples" className="mt-5 grid gap-3 sm:grid-cols-2">
          <Link className="panel p-5 hover:border-accent" href="/resources/compound-search/">
            <h2 className="link text-lg font-semibold">Trace an aspirin record</h2>
            <p className="mt-2 text-sm leading-relaxed text-fg-muted">Confirm a ligand, follow two hops and check which target is actually linked to the compound.</p>
          </Link>
          <Link className="panel p-5 hover:border-accent" href="/resources/assay-comparison/">
            <h2 className="link text-lg font-semibold">Compare assay measurements</h2>
            <p className="mt-2 text-sm leading-relaxed text-fg-muted">Choose a protein and species. Work through a unit conversion, a bound and a conflicting assay before exporting.</p>
          </Link>
        </section>
        <nav className="mt-4 flex flex-wrap gap-x-5 gap-y-2 text-sm" aria-label="On this page">
          <a className="link py-2" href="#start">Video</a>
          <a className="link py-2" href="#search-depth">Search depth</a>
          <a className="link py-2" href="#excel">Excel files</a>
          <a className="link py-2" href="#pdf">PDF guides</a>
          <a className="link py-2" href="#questions">Common questions</a>
        </nav>
        <section className="panel mt-6 grid min-w-0 gap-5 p-5 md:grid-cols-2 md:items-center" aria-labelledby="start">
          <div className="min-w-0">
            <h2 id="start" className="scroll-mt-32 text-lg font-semibold">Follow a search from query to evidence</h2>
            <p className="mt-2 text-sm leading-relaxed text-fg-muted">
              Watch a two-hop search for Aspirin and Tubulin in an earlier version. The old sample card has been retired. A separate human EGFR example shows how to check comparable records and export a shortlist.
            </p>
            <p className="mt-2 text-xs text-fg-muted">1 min 40 sec · English captions · Search waits shortened</p>
            <div className="mt-4 flex flex-wrap gap-3">
              <Link href="/" className={btnPrimary}>Open workspace <ArrowRightIcon className="h-4 w-4" /></Link>
              <a className={btnSecondary} href="/walkthrough/research.mp4" download>Save MP4</a>
            </div>
          </div>
          <div className="min-w-0"><Walkthrough /></div>
        </section>
        <section id="search-depth" className="mt-8 scroll-mt-32">
          <h2 className="text-lg font-semibold">Choosing search depth</h2>
          <p className="mt-2 text-sm leading-relaxed text-fg-muted">One hop follows direct links from the starting record. Two hops follow links from those neighbours. More hops can add indirect associations and take longer. Depth never guarantees completeness. Check the identities and source coverage in Run details.</p>
          <h2 id="excel" className="mt-6 scroll-mt-32 text-lg font-semibold">Which Excel file should I use?</h2>
          <table aria-labelledby="excel" className="w-full table-fixed text-left text-sm [overflow-wrap:anywhere] sm:table-auto">
            <thead><tr><th scope="col" className="py-2">Download</th><th scope="col">What it includes</th></tr></thead>
            <tbody>{[
              ['Full research workbook','Original enriched_data.xlsx for the whole run, independent of filters and checks.'],
              ['Overview · Filtered compounds','All matching scored compounds in table order, including property columns.'],
              ['Evidence · Matching measurements','All pages in Evidence sort order, using its own filters.'],
              ['Evidence · Checked rows','All checked measurements, including hidden checks. No save needed.'],
              ['Evidence · Saved shortlist','Last saved selection with project and private notes. Review before sharing.'],
              ['Build QSAR dataset · Cohort + manifest','One compatible checked cohort with structures, provenance and decisions for the rest of the run.']
            ].map(([name,scope])=><tr key={name} className="border-t border-line"><th scope="row" className="py-3 pr-4 align-top font-medium">{name}</th><td className="py-3 text-fg-muted">{scope}</td></tr>)}</tbody>
          </table>
        </section>
        <h2 id="pdf" className="mb-3 mt-8 scroll-mt-32 text-lg font-semibold">PDF guides</h2>
        <ul className="space-y-3">
          {guides.map(([title, file, description]) => (
            <li key={file} className="panel flex flex-col gap-3 p-5 sm:flex-row sm:items-center sm:gap-6">
              <div className="flex-1">
                <h3 className="font-semibold">{title}</h3>
                <p className="mt-1 text-sm leading-relaxed text-fg-muted">{description}</p>
              </div>
              <a className={btnSecondary} download aria-label={`Download PDF · ${title}`}
                href={`/downloads/Chemical-Data-Extractor-${file}.pdf`}>
                <DownloadIcon className="h-4 w-4" />Download PDF
              </a>
            </li>
          ))}
        </ul>
        <h2 id="questions" className="mb-3 mt-8 scroll-mt-32 text-lg font-semibold">Common questions</h2>
        {questions.map(([question, answer]) => (
          <details key={question} className="border-t border-line py-4 text-sm">
            <summary className="cursor-pointer font-semibold">{question}</summary>
            <p className="mt-2 max-w-3xl leading-relaxed text-fg-muted">{answer}</p>
          </details>
        ))}
      </main>
      <SiteFooter />
    </div>
  );
}
