'use client';

import Link from 'next/link';
import type { ReactNode } from 'react';
import ThemeToggle from '@/components/ThemeToggle';
import { BookIcon, LogoMark } from '@/components/icons';

type PageId = 'app' | 'resources' | 'info';

interface HeaderProps {
  /** Which section is current, for the nav's aria-current state. */
  current: PageId;
  /** In-page tabs. Only the search workspace has them. */
  nav?: ReactNode;
  /** The account trigger lives here so AccountPanel keeps ownership of it. */
  accountSlot?: ReactNode;
}

/**
 * Wordmark glyph: the brand mark from the supplied logo, with the product
 * name beside it as live text so it stays selectable and readable in both
 * themes rather than being baked into a bitmap.
 */
function Mark() {
  return (
    <span className="brandIcon">
      <LogoMark className="h-9 w-8" />
    </span>
  );
}

/** Sticky masthead shared by every page. */
export function SiteHeader({ current, nav, accountSlot }: HeaderProps) {
  const resourcesActive = current === 'resources';

  return (
    <header className="masthead sticky top-0 z-40 border-b border-line bg-canvas/90 backdrop-blur-md">
      <div className="mx-auto w-full max-w-content px-4 sm:px-6">
        <div className="toolbar flex h-14 items-center gap-1 sm:gap-3">
          <Link
            href="/"
            className="flex shrink-0 sm:min-w-0 sm:shrink items-center gap-2.5 rounded-md"
            aria-label="Chemical Data Extractor — home"
          >
            <Mark />
            <span className="wordmark hidden min-w-0 truncate text-[15px] font-semibold tracking-tight text-fg sm:block">
              Chemical Data Extractor
            </span>
          </Link>

          <div className="tools ml-auto flex shrink-0 items-center gap-1 sm:gap-2">
            <nav
              aria-label="Sections"
              className="hidden items-center gap-1 lg:flex"
            >
              {nav}
              {nav && <span aria-hidden className="mx-1 h-5 w-px bg-line" />}
              <Link
                href="/resources/"
                aria-current={resourcesActive ? 'page' : undefined}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-sm font-medium transition-colors ${
                  resourcesActive
                    ? 'bg-surface-3 text-fg'
                    : 'text-fg-muted hover:bg-surface-2 hover:text-fg'
                }`}
              >
                <BookIcon className="h-4 w-4" />
                Resources
              </Link>
            </nav>
            <span aria-hidden className="hidden h-5 w-px bg-line lg:block" />
            <Link href="/pricing/" className="pricingNav shrink-0 rounded-md px-1 py-2 text-sm font-semibold text-accent hover:underline">Pricing</Link>
            <ThemeToggle className="themePicker" />
            {accountSlot}
          </div>
        </div>

        {/* On narrow screens the section tabs get their own row rather than
            competing with the theme switcher for the same line. */}
        <div className="smallNav -mx-1 flex items-center gap-0.5 overflow-x-auto pb-2 sm:gap-1 lg:hidden">
          {nav}
          {nav ? <span aria-hidden className="mx-0.5 h-4 w-px shrink-0 bg-line sm:mx-1" /> : <Link href="/" className="rounded-md px-2 py-2 text-sm font-medium">Search</Link>}
          <Link
            href="/resources/"
            aria-current={resourcesActive ? 'page' : undefined}
            className={`inline-flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1.5 text-sm font-medium transition-colors sm:px-2.5 ${
              resourcesActive
                ? 'bg-surface-3 text-fg'
                : 'text-fg-muted hover:bg-surface-2 hover:text-fg'
            }`}
          >
            <BookIcon className="h-4 w-4" />
            Resources
          </Link>
        </div>
      </div>
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="mt-auto border-t border-line bg-sunken">
      <div className="mx-auto w-full max-w-content px-4 py-6 sm:px-6">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex items-center gap-2.5">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent-soft">
                <LogoMark className="h-[18px] w-[18px]" />
              </span>
              <p className="text-sm font-semibold text-fg">Chemical Data Extractor</p>
            </div>
            <p className="mt-1 text-xs text-fg-subtle">InSilicoFusion · Built by Sumanta</p>
          </div>
          <div className="min-w-0">
            <nav aria-label="Site information" className="flex flex-wrap gap-x-5 text-sm">
              <Link href="/resources/" className="link py-3">Research guides</Link>
              <Link href="/about/" className="link py-3">About</Link>
              <Link href="/contact/" className="link py-3">Contact</Link>
              <Link href="/privacy/" className="link py-3">Privacy Policy</Link>
            </nav>
          </div>
        </div>
      </div>
    </footer>
  );
}
