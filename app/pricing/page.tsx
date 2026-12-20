'use client';

import AccountPanel from '@/components/AccountPanel';
import { SiteHeader, SiteFooter } from '@/components/SiteChrome';

export default function PricingPage() {
  return <div className="flex min-h-screen flex-col">
    <SiteHeader current="app"/>
    <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-10 sm:px-6">
      <p className="eyebrow">Research access</p>
      <h1 className="mt-2 text-3xl font-semibold tracking-tight">Plans and pricing</h1>
      <p className="mb-7 mt-3 text-fg-muted">Choose a search allowance for your research. Prices are in INR. Pay once with Razorpay, with no automatic renewal.</p>
      <AccountPanel pricingPage open={false} onOpen={()=>{}} onClose={()=>{}}/>
      <a className="mt-6 inline-block text-sm text-accent underline" href="/resources/">Review search methods and export formats</a>
    </main>
    <SiteFooter/>
  </div>
}
