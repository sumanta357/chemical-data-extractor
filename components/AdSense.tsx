'use client';

// Keep the load-error handler on the async tag. React otherwise hoists it ahead
// of the fragment check during static export. The marker is local to this tag.
export default function AdSense() {
  return <>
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
      onError={event => { event.currentTarget.dataset.loadError = 'true'; }}
    />
  </>;
}
