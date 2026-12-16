/**
 * Serve a signed export link from the origin the reader is actually on.
 *
 * The signature covers (search, file, expiry), not the host, so the path is
 * portable. A route handler only sees the deployment's internal address, which
 * is why a minted link can name a host the browser cannot reach (0.0.0.0, a
 * private 10.x address behind a proxy). Rewriting the origin keeps the token
 * intact and makes the URL usable for a download or a Cytoscape "from URL"
 * import from the page the reader has open.
 */
export function sameOriginLink(link: string): string {
  if (typeof window === 'undefined' || !link) return link;
  try {
    const parsed = new URL(link, window.location.origin);
    // Keep a link that already names a public host: a hosted engine signs it
    // with its own secret, and that host is the one that can verify it. Only
    // an address the browser cannot reach (0.0.0.0, a loopback or private IP,
    // a single-label container name) is moved to the page's own origin.
    if (parsed.origin !== window.location.origin && !isUnreachableHost(parsed.hostname)) {
      return link;
    }
    return `${window.location.origin}${parsed.pathname}${parsed.search}`;
  } catch {
    return link;
  }
}

function isUnreachableHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  if (!host) return true;
  if (host === 'localhost' || host === '0.0.0.0' || host === '[::]' || host === '[::1]') return true;
  if (/^127\./.test(host) || /^10\./.test(host) || /^192\.168\./.test(host)) return true;
  if (/^172\.(1[6-9]|2\d|3[01])\./.test(host)) return true;
  // A single-label name (e.g. the container id behind the preview proxy) is
  // only resolvable inside the deployment network.
  return /^[a-z0-9-]+$/.test(host);
}
