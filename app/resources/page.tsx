'use client';

/**
 * Documentation and downloads.
 *
 * Every file here is a static asset served straight from the exported UI, so a
 * download link works offline and needs no API. Each entry states what the file
 * contains and when to download it, so the list can be scanned rather than
 * browsed.
 */

import Link from 'next/link';
import { SiteFooter, SiteHeader } from '@/components/SiteChrome';
import { ArrowRightIcon, DownloadIcon } from '@/components/icons';
import { btnPrimary, btnSecondary, cx } from '@/components/ui';

interface Resource {
  file: string;
  title: string;
  kind: string;
  meta: string;
  contains: string;
  when: string;
  primary?: boolean;
}

const RESOURCES: Resource[] = [
  {
    file: '/downloads/Chemical-Data-Extractor-User-Tutorial.pdf',
    title: 'User Tutorial',
    kind: 'PDF',
    meta: '15 pages · complete guide',
    contains: 'The whole app, end to end, with a fix for each common error.',
    when: 'Read once, then keep as the reference.',
    primary: true,
  },
  {
    file: '/downloads/Chemical-Data-Extractor-Quick-Reference.pdf',
    title: 'Quick Reference',
    kind: 'PDF',
    meta: '4 pages · desk card',
    contains: 'Search steps, hop costs, status values and the file map.',
    when: 'Keep it open while you work.',
  },
  {
    file: '/downloads/Chemical-Data-Extractor-Export-Formats-Reference.pdf',
    title: 'Export Formats Reference',
    kind: 'PDF',
    meta: '5 pages · data dictionary',
    contains: 'Column-by-column notes for every export, sheet by sheet.',
    when: 'Open it before you write an import script.',
  },
  ];

const FAQ = [
  {
    question: 'Where do my own search results come from?',
    answer:
      'Each search lists its own files in the workspace. They are removed about 30 minutes ' +
      'after the search. The files on this page never expire.',
  },
  {
    question: 'Do I need an account to download these?',
    answer: 'No. An account is only needed to run a search.',
  },
];

export default function ResourcesPage() {
  return (
    <div className="flex min-h-screen flex-col">
      <SiteHeader current="resources" />

      <main className="mx-auto w-full max-w-content flex-1 px-4 py-7 sm:px-6 sm:py-9">
        <div className="max-w-3xl">
          <h1 className="text-[26px] font-semibold leading-[1.2] tracking-tight text-fg sm:text-[30px]">
            Guides
          </h1>
          <p className="mt-2 text-[15px] leading-relaxed text-fg-muted">
            Static downloads. They never expire.
          </p>
        </div>

        <ul className="mt-8 space-y-3">
          {RESOURCES.map((item) => (
            <li key={item.file}>
              <article className="panel overflow-hidden transition-colors hover:border-line-strong">
                <div className="flex flex-col gap-4 p-5 sm:flex-row sm:items-start sm:gap-6">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        aria-hidden
                        className="rounded border border-line bg-surface-2 px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase text-fg-muted"
                      >
                        {item.kind}
                      </span>
                      <h2 className="text-sm font-semibold text-fg">{item.title}</h2>
                      <span className="text-xs text-fg-subtle">{item.meta}</span>
                    </div>
                    <p className="mt-1.5 text-sm leading-relaxed text-fg-muted">
                      {item.contains} <span className="text-fg-subtle">{item.when}</span>
                    </p>
                  </div>

                  <div className="shrink-0 sm:pt-0.5">
                    <a
                      href={item.file}
                      download
                      className={cx(
                        item.primary ? btnPrimary : btnSecondary,
                        'w-full sm:w-auto'
                      )}
                    >
                      <DownloadIcon className="h-4 w-4" />
                      Download {item.kind}
                    </a>
                  </div>
                </div>
              </article>
            </li>
          ))}
        </ul>

        <section className="mt-10" aria-labelledby="resources-faq">
          <h2 id="resources-faq" className="text-base font-semibold text-fg">
            Questions
          </h2>
          <dl className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
            {FAQ.map((entry) => (
              <div key={entry.question} className="panel p-4">
                <dt className="text-sm font-medium text-fg">{entry.question}</dt>
                <dd className="mt-1.5 text-sm leading-relaxed text-fg-muted">
                  {entry.answer}
                </dd>
              </div>
            ))}
          </dl>
        </section>

        <div className="mt-10 flex flex-col gap-3 rounded-lg bg-accent-soft px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-fg">Run your first search.</p>
          <Link href="/" className={btnPrimary}>
            Open the workspace
            <ArrowRightIcon className="h-4 w-4" />
          </Link>
        </div>
      </main>

      <SiteFooter />
    </div>
  );
}
