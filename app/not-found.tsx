import ReadingPage from '@/components/ReadingPage';

export default function NotFound() {
  return <ReadingPage title="Page not found">
    <p>Check the address or go to <a href="/">Search</a> or <a href="/resources/">Resources</a>.</p>
    <p>For an older download, reopen the run from History to check which files are still available.</p>
  </ReadingPage>;
}
