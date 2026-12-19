import Link from 'next/link';
import { SiteFooter, SiteHeader } from '@/components/SiteChrome';
import Walkthrough from '@/components/Walkthrough';
import { ArrowRightIcon, DownloadIcon } from '@/components/icons';
import { btnPrimary, btnSecondary } from '@/components/ui';

const guides = [
  ['User Tutorial', 'User-Tutorial', 'Start with a public example, choose a task and trace a measurement back to its source. Save notes and reopen a run from History.'],
  ['Quick Reference', 'Quick-Reference', 'Keep the search steps, comparison checks and recovery tips beside your results.'],
  ['Export Formats Reference', 'Export-Formats-Reference', 'Choose between the full workbook, private shortlist and QSAR cohort. Match CSV identifiers and check the run record.'],
];

const questions = [
  ['Which Excel file should I use?', 'Download enriched_data.xlsx for the full run available on your plan. Evidence filters leave it unchanged. Download saved shortlist · Excel for your saved rows and citations. Export cohort + manifest adds a record of inclusion and exclusion decisions.'],
  ['Can I compare two IC50 values?', 'First match the exact target, species, assay ID, class, format and endpoint. Check the original protocol and qualifiers. A shared unit alone is insufficient. Keep bounds such as <10 nM separate from exact values.'],
  ['What if a source is missing?', 'Expand Source coverage. A timeout, an unqueried source and a completed lookup with zero records mean different things. Older runs may have unknown coverage. Retry with an exact identifier before drawing conclusions.'],
  ['How do I keep a run?', 'Open Run details, then Research notebook. Save a private project and notes, and download the JSON run record alongside your files. Local exports normally expire after 24 hours and may be removed earlier. History and notes do not preserve the files.'],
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
        <section className="panel mt-6 grid min-w-0 gap-5 p-5 md:grid-cols-2 md:items-center" aria-labelledby="start">
          <div className="min-w-0">
            <h2 id="start" className="text-lg font-semibold">Follow a search from query to evidence</h2>
            <p className="mt-2 text-sm leading-relaxed text-fg-muted">
              Watch a two-hop search for Aspirin and Tubulin. A separate human EGFR example shows how to check comparable records and export a shortlist.
            </p>
            <p className="mt-2 text-xs text-fg-muted">1 min 40 sec · English captions · Search waits shortened</p>
            <div className="mt-4 flex flex-wrap gap-3">
              <Link href="/" className={btnPrimary}>Open workspace <ArrowRightIcon className="h-4 w-4" /></Link>
              <a className={btnSecondary} href="/walkthrough/research.mp4" download>Save MP4</a>
            </div>
          </div>
          <div className="min-w-0"><Walkthrough /></div>
        </section>
        <section className="mt-4 flex flex-col gap-4 rounded-xl border border-accent-line bg-accent-soft p-5 sm:flex-row sm:items-center" aria-labelledby="sample">
          <div className="flex-1">
            <h2 id="sample" className="font-semibold">Try the public Tubulin example</h2>
            <p className="mt-1 text-sm leading-relaxed text-fg-muted">
              Open Public example in the workspace or download the three cited HeLa cell measurements here.
              They measure cellular response, not direct binding at the colchicine site. No sign-in required.
            </p>
          </div>
          <a className={btnSecondary} href="/api/example/tubulin/excel" download>
            <DownloadIcon className="h-4 w-4" />Download sample Excel
          </a>
        </section>
        <h2 className="mb-3 mt-8 text-lg font-semibold">PDF guides</h2>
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
        <h2 className="mb-3 mt-8 text-lg font-semibold">Common questions</h2>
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
