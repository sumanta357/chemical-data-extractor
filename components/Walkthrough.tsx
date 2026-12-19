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
