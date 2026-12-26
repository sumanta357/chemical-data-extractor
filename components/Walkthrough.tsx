'use client';

import { useRef } from 'react';
import { ArrowRightIcon, CloseIcon } from './icons';
import { TaskIcon } from './ResearchIntro';

export default function Walkthrough() {
  return (
    <>
      <video className="w-full rounded-lg bg-black" controls playsInline preload="none"
        aria-label="Play the Aspirin and Tubulin research walkthrough" poster="/walkthrough/poster.jpg">
        <source src="/walkthrough/research.mp4" type="video/mp4" />
        <source src="/walkthrough/research.webm" type="video/webm" />
        <track kind="captions" src="/walkthrough/research.vtt" srcLang="en" label="English" />
      </video>
      <a className="mt-2 inline-block text-sm text-accent underline" href="/walkthrough/transcript.txt">
        Read the timed transcript
      </a>
    </>
  );
}

export function ResearchGuides() {
  const dialog = useRef<HTMLDialogElement>(null);
  return <section className="homeGuides" aria-labelledby="guideHeading">
    <div className="guideHeading">
      <h2 id="guideHeading">Research guides</h2>
      <a href="/resources/">All resources <ArrowRightIcon className="h-4 w-4"/></a>
    </div>
    <div className="guideGrid">
      <button type="button" className="videoLaunch" aria-haspopup="dialog" onClick={()=>{
        dialog.current?.showModal();
        // If media playback is blocked the native controls and transcript remain available.
        void dialog.current?.querySelector('video')?.play().catch(()=>{});
      }}>
        <span className="guideIcon"><svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="currentColor"><path d="M6 4a1 1 0 0 1 1.5-.87l14 8a1 1 0 0 1 0 1.74l-14 8A1 1 0 0 1 6 20Z"/></svg></span>
        <span><strong>Watch a two-hop search</strong><small>Video walkthrough · 1:40</small></span>
      </button>
      <a href="/resources/compound-search/">
        <span className="guideIcon"><TaskIcon name="Find molecules"/></span>
        <span><strong>Trace an aspirin record</strong><small>From ligand to target</small></span>
        <ArrowRightIcon className="h-4 w-4"/>
      </a>
      <a href="/resources/assay-comparison/">
        <span className="guideIcon"><TaskIcon name="chart"/></span>
        <span><strong>Compare assay measurements</strong><small>Units, qualifiers and citations</small></span>
        <ArrowRightIcon className="h-4 w-4"/>
      </a>
    </div>
    <dialog ref={dialog} aria-labelledby="filmTitle" className="filmDialog" onClose={()=>dialog.current?.querySelector('video')?.pause()}>
      <div className="guideHeading">
        <h2 id="filmTitle">Aspirin and Tubulin · Two hops</h2>
        <button type="button" aria-label="Close walkthrough" className="p-2" onClick={()=>dialog.current?.close()}><CloseIcon className="h-5 w-5"/></button>
      </div>
      <p className="mb-4 text-sm text-fg-muted">Recorded with public examples in an earlier version. Waits are shortened. The old sample download has been retired. Confirm the ID, species or structure if prompted.</p>
      <Walkthrough/>
    </dialog>
  </section>;
}
