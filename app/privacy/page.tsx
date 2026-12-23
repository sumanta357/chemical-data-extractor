import ReadingPage, { SupportEmail } from '@/components/ReadingPage';

export const metadata = {
  title: 'Privacy Policy | InSilicoFusion Chemistry',
  description: 'How Chemical Data Extractor handles account details, searches, saved results, browser storage, optional services and privacy requests.',
};

export default function Privacy() {
  return <ReadingPage title="Privacy Policy">
    <p>InSilicoFusion operates Chemical Data Extractor at chem.insilicofusion.in. You can read the guides and watch the walkthrough without an account. Use public scientific identifiers. Keep patient data, confidential structures and unpublished research out of searches and prompts.</p>
    <nav aria-label="Privacy topics" className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
      <a href="#research">Research</a><a href="#account">Accounts</a>
      <a href="#storage">Cookies and ads</a><a href="#choices">Your choices</a>
    </nav>
    <h2 id="research">Searches, results and optional tools</h2>
    <p>When you check an identity or run a search, we send terms and relevant identifiers to scientific sources such as ChEMBL, PubChem and UniProt. Following a graph can involve further lookups for related records. Even an identity check that uses no credit can send your input to a provider.</p>
    <p>We store run identifiers, queries, settings, timestamps, progress, results and file references to run jobs and reopen history. Saved projects, notes and shortlist snapshots are linked to your account. Files can include your query, source data and, in saved shortlists, private notes. Anyone with a working signed download link may be able to retrieve that file. Share links and workbooks carefully.</p>
    <p><strong>Optional requests.</strong> Starting a literature lookup sends the search term to Europe PMC. Confirming an AI request sends the prompt and displayed context to configured AI services. Depending on the configuration these can include OpenCode Zen, AgentRouter and Google Gemini. A failed request may be retried with another provider. Skip these actions to avoid those transfers. External record links open sites with their own privacy practices.</p>
    <h2 id="account">Sign-in, access and payment</h2>
    <p>Supabase handles authentication, email verification and password recovery. If you choose Google sign-in, Google also processes the sign-in. We use your user ID, email, verification status, name if provided, plan, search and AI usage to manage access and credits. An academic profile can include an academic email, institution, role, ID and phone number.</p>
    <p>When you choose a paid checkout, Razorpay handles payment details. We use order and payment identifiers, amounts, dates and payment status to verify purchases and apply access. The site owner can review account, academic, usage, payment status and operational job information for administration and support.</p>
    <p>Our hosting and application services process connection details such as IP address, browser information, requested path and time to serve requests and diagnose errors. When you email support we receive your address and the details you send.</p>
    <h2 id="storage">Cookies, browser storage and advertising</h2>
    <p>We use browser local storage for your theme choice and to keep a Supabase session signed in. If guest searches are available, this browser can remember up to 20 recent guest queries with their IDs and times. Sign-in and checkout providers may use cookies or similar storage for their own sessions and security.</p>
    <p>We use Google AdSense. Loading the advertising script connects your browser to Google, even when no ad appears. Google and other advertising vendors may read or place cookies and use web beacons, IP addresses and other identifiers to deliver and measure ads and detect fraud. Google sign-in and optional AI processing are separate from advertising.</p>
    <p>Where personalized advertising is enabled, Google and its partners may use advertising cookies to select ads based on past visits to this site and other websites. You can <a href="https://myadcenter.google.com/">manage or turn off Google ad personalization</a>, review <a href="https://policies.google.com/technologies/partner-sites">how Google uses partner-site data</a> and <a href="https://optout.aboutads.info/">opt out with participating advertising providers</a>. Where a consent message appears, use its privacy options to review your choices. Turning off personalization may still allow other ads. These choices do not clear your research history.</p>
    <h2 id="choices">Storage periods and your choices</h2>
    <p>Local exports are normally eligible for cleanup after 24 hours and may be removed sooner for space. A separate archive may remain if cloud storage is enabled. Expiry of a download does not delete your run history, notes, saved evidence, account or payment records. There is no single automatic deletion period for those records, backups or logs.</p>
    <p>Sign out on shared devices. To remove local preferences and stored sessions, clear site data for this domain in your browser. Blocking storage can interrupt sign-in or checkout. Clearing browser data does not erase information stored on the server.</p>
    <p>To ask about your data, request a copy or correction, or request deletion, email <SupportEmail /> from the account address and state which records you mean. We may need to confirm your identity. Some records may need to be retained for payment disputes or legal obligations. Do not send passwords, access links, card details or research files.</p>
    <p>Read the providers’ privacy information for <a href="https://supabase.com/privacy">Supabase</a>, <a href="https://razorpay.com/privacy/">Razorpay</a> and <a href="https://policies.google.com/privacy">Google</a>.</p>
  </ReadingPage>;
}
