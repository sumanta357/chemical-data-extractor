import type { ReactNode } from 'react';
import { SiteFooter, SiteHeader } from '@/components/SiteChrome';

export function SupportEmail() {
  return <a href="mailto:support@insilicofusion.in">support@insilicofusion.in</a>;
}

export default function ReadingPage({ title, guide, children }: {
  title: string;
  guide?: boolean;
  children: ReactNode;
}) {
  return <div className="flex min-h-screen flex-col">
    <SiteHeader current={guide ? 'resources' : 'info'} />
    <main className="mx-auto w-full max-w-3xl flex-1 px-5 py-8 sm:py-12">
      {guide ? <a className="link text-sm" href="/resources/">← All resources</a>
        : <p className="eyebrow">InSilicoFusion Chemistry</p>}
      <h1 className="mb-5 mt-2 text-3xl font-semibold tracking-tight sm:text-4xl">{title}</h1>
      <article className="reading">{children}</article>
    </main>
    <SiteFooter />
  </div>;
}
