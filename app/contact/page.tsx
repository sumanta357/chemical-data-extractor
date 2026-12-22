import ReadingPage, { SupportEmail } from '@/components/ReadingPage';

export const metadata = {
  title: 'Contact and corrections | InSilicoFusion Chemistry',
  description: 'Contact InSilicoFusion about a chemistry record, a broken download, account access, billing or a privacy request.',
};

export default function Contact() {
  return <ReadingPage title="Contact InSilicoFusion">
    <p>Email <SupportEmail /> for Chemical Data Extractor support, corrections and privacy requests.</p>
    <h2>Report a scientific issue</h2>
    <p>Include a public source identifier, the screen you were using and what you expected to see. For example, if a target looks wrong, give the public compound and target IDs, organism and assay ID if known. Check the source record first so we can distinguish a display error from a database update.</p>
    <h2>Get help with an account or download</h2>
    <p>Write from your account email. Include the date, browser and the exact error message after removing private details. For a payment issue, include the order reference only. Never send passwords, one-time codes, payment credentials, private notes or signed download links.</p>
    <h2>Ask about personal data</h2>
    <p>Use the subject “Privacy request” and tell us whether you need access, correction or deletion. Read the <a href="/privacy/">Privacy Policy</a> for storage choices. For search and export instructions, start with <a href="/resources/">Resources</a>.</p>
  </ReadingPage>;
}
