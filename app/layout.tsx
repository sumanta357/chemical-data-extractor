import type { Metadata, Viewport } from 'next';
import './globals.css';

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  colorScheme: 'light dark',
};

/**
 * Applied before first paint so a dark-mode visitor never sees a white flash
 * and a light-mode visitor never sees a black one. It reads the stored
 * preference, falls back to the operating system, and writes the resolved
 * theme onto <html> as both a class and a data attribute.
 */
const THEME_BOOTSTRAP = `(function(){try{
var k='cde-theme';var s=localStorage.getItem(k);
var m=window.matchMedia('(prefers-color-scheme: light)').matches?'light':'dark';
var t=(s==='light'||s==='dark')?s:m;
document.documentElement.classList.remove('light','dark');
document.documentElement.classList.add(t);
document.documentElement.setAttribute('data-theme',t);
document.documentElement.style.colorScheme=t;
}catch(e){document.documentElement.classList.add('dark')}})();`;

export const metadata: Metadata = {
  metadataBase: new URL('https://chem.insilicofusion.in'),
  alternates: { canonical: './' },
  title: 'Chemical Data Extractor | InSilicoFusion Chemistry',
  description:
    'Trace compound and protein records, check assay context and export cited evidence. Read public guides to chemical identity, graph links and measurements.',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    // `dark` is the server-rendered default; the script below corrects it
    // before paint if the visitor prefers light.
    <html lang="en" className="dark" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOTSTRAP }} />
        {/* The server cannot see an implicit sign-in token in the URL fragment. */}
        <script dangerouslySetInnerHTML={{ __html: `if (/(?:^#|&)(?:access_token|refresh_token|id_token)=/.test(location.hash)) {
          var policy = document.createElement('meta');
          policy.httpEquiv = 'Content-Security-Policy';
          policy.content = "script-src 'self' 'unsafe-inline'";
          document.head.appendChild(policy);
        }` }} />
        <script
          async
          src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-8239059612529621"
          crossOrigin="anonymous"
        />
      </head>
      <body className="min-h-screen bg-canvas font-sans text-fg antialiased">
        {children}
      </body>
    </html>
  );
}
