"""Check the actual static export served by a local test container, without JavaScript."""
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen
from urllib.error import HTTPError
from xml.etree import ElementTree
import sys

base = sys.argv[1]
assert base.startswith("http://127.0.0.1:")
domain = "https://chem.insilicofusion.in"
routes = {"/", "/pricing/", "/about/", "/contact/", "/privacy/", "/resources/",
          "/resources/compound-search/", "/resources/assay-comparison/"}


class Markup(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def values(self, tag, attr):
        return [a[attr] for t, a in self.tags if t == tag and attr in a]


def read(path):
    with urlopen(base + path, timeout=10) as response:
        assert "noindex" not in response.headers.get("X-Robots-Tag", ""), path
        return response.read().decode(), response.headers.get_content_type()


rules, kind = read("/robots.txt")
assert kind == "text/plain" and "Sitemap: " + domain + "/sitemap.xml" in rules
assert [x for x in rules.splitlines() if x.startswith("Disallow:")] == ["Disallow: /api/"]
xml, kind = read("/sitemap.xml")
assert kind in ("application/xml", "text/xml")
urls = [item.text for item in ElementTree.fromstring(xml).findall("{*}url/{*}loc")]
assert sorted(urls) == sorted(domain + route for route in routes)
titles, pages = set(), {}
for path in sorted(routes):
    html, kind = read(path)
    assert kind == "text/html"
    page = pages[path] = Markup(html)
    assert sum(tag == "h1" for tag, _ in page.tags) == 1, path
    title = html.split("<title>")[1].split("</title>")[0]
    assert title and title not in titles, path
    titles.add(title)
    canonical = [a["href"] for t, a in page.tags if t == "link" and a.get("rel") == "canonical"]
    assert len(canonical) == 1 and canonical[0].rstrip("/") == (domain + path).rstrip("/"), (path, canonical)
    assert not any(t == "meta" and a.get("name") == "robots" and "noindex" in a.get("content", "")
                   for t, a in page.tags), path
    head_html = html.split("</head>", 1)[0]
    head = Markup(head_html)
    assert head_html.index("location.hash") < head_html.index("adsbygoogle.js"), path
    loader = "https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-8239059612529621"
    external = [src for src in page.values("script", "src") if not src.startswith("/_next/")]
    assert external == [loader], (path, external)
    assert any(t == "script" and a.get("src") == loader and "async" in a
               and a.get("crossorigin") == "anonymous" for t, a in head.tags), path
    assert {"/privacy/", "/about/", "/contact/", "/resources/"} <= set(page.values("a", "href")), path
    if path in ("/contact/", "/privacy/"):
        assert "mailto:support@insilicofusion.in" in page.values("a", "href")
    if path == "/privacy/":
        assert "We use Google AdSense" in html and "https://optout.aboutads.info/" in html
        assert "https://myadcenter.google.com/" in page.values("a", "href")
        assert all(word in html for word in ("Supabase", "Razorpay", "AdSense", "cookies", "deletion"))
for path, page in pages.items():
    for href in page.values("a", "href"):
        link = urlsplit(urljoin(domain + path, href))
        if link.scheme == "mailto" or link.netloc != urlsplit(domain).netloc:
            continue
        if link.path.startswith(("/walkthrough/", "/downloads/")):
            with urlopen(base + link.path, timeout=10) as response:
                assert response.headers.get_content_type() != "text/html" and response.read(1)
            continue
        assert link.path in pages, (path, href)
        if link.fragment:
            assert any(a.get("id") == link.fragment for _, a in pages[link.path].tags), (path, href)
for path in ("/missing-review-page/", "/ads.txt"):
    try:
        read(path)
    except HTTPError as error:
        assert error.code == 404, path
    else:
        raise AssertionError(path)
print("PASS eight public pages, metadata, privacy choices, local links, sitemap, robots and missing pages")
