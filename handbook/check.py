"""Verify the assembled site against the source map and a published lifecycle build."""

import io
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

from .sources import CATALOG, HOST, LIFECYCLE, Source, git, git_env, read_json, require

LINES = ("/", "/0.6.x/", "/next/")
ERRORS = {"404.html", "0.6.x/404.html", "next/404.html"}


def route(filename):
    path = "/" + filename
    return path.removesuffix("index.html") if path.endswith("/index.html") else path


def internal(base, href):
    url = urlsplit(urljoin(HOST + base, href))
    if url.netloc != urlsplit(HOST).netloc:
        return None
    return unquote(url.path), unquote(url.fragment)


class Page(HTMLParser):
    def __init__(self, data):
        super().__init__()
        self.canonical = None
        self.redirect = None
        self.ids = set()
        self.headings = {}
        self.resources = []
        self.index_url = None
        self.noindex = False
        self.in_heading = None
        self.feed(data.decode())
        self.close()

    def handle_starttag(self, tag, raw):
        attrs = dict(raw)
        element_id = attrs.get("id")
        if element_id:
            require(element_id not in self.ids, f"duplicate id {element_id}")
            self.ids.add(element_id)
        if tag in ("h2", "h3", "h4", "h5", "h6") and element_id:
            self.headings[element_id] = ""
            self.in_heading = element_id
        if tag == "meta" and attrs.get("name") == "robots":
            self.noindex = "noindex" in attrs.get("content", "")
        if tag == "link" and attrs.get("rel") == "canonical":
            require(not self.canonical, "multiple canonical links")
            self.canonical = attrs.get("href")
        if tag == "meta" and attrs.get("http-equiv", "").lower() == "refresh":
            match = re.fullmatch(r"0;\s*url=(.+)", attrs["content"], re.IGNORECASE)
            require(match and not self.redirect, "invalid refresh")
            self.redirect = match[1]
        if tag in ("img", "script", "source") and attrs.get("src"):
            self.resources.append(attrs["src"])
        if tag == "link" and attrs.get("rel") in ("stylesheet", "icon"):
            self.resources.append(attrs["href"])
        if "data-search-index" in attrs:
            self.index_url = attrs["data-search-index"]

    def handle_data(self, text):
        if self.in_heading is not None:
            self.headings[self.in_heading] += text

    def handle_endtag(self, tag):
        if tag in ("h2", "h3", "h4", "h5", "h6"):
            self.in_heading = None


def landing(pages, url):
    seen = set()
    while True:
        require(url in pages and url not in seen, f"missing or circular redirect at {url}")
        doc = pages[url]
        if not doc.redirect:
            return url, len(seen)
        seen.add(url)
        target = internal(url, doc.redirect)
        require(target and not target[1], f"unsupported redirect at {url}")
        url = target[0]


def published(repo):
    """Read the recorded Pages tree locally. The edge and nightly channels are separately owned."""
    previous = Source(repo, LIFECYCLE["pages"])
    names = sorted(
        name
        for name in previous.files
        if name.endswith(".html") and not name.startswith(("edge/", "nightly/"))
    )
    require(all(previous.files[name] == "100644" for name in names), "unexpected Pages file mode")
    query = "".join(f"{previous.commit}:{name}\n" for name in names).encode()
    raw = subprocess.check_output(
        ["git", "--no-replace-objects", "-C", str(repo), "cat-file", "--batch"],
        input=query,
        env=git_env(),
    )
    items = io.BytesIO(raw)
    pages = {}
    for name in names:
        header = items.readline().split()
        require(len(header) == 3 and header[1] == b"blob", "missing published blob")
        pages[route(name)] = Page(items.read(int(header[2])))
        require(items.read(1) == b"\n", "truncated batch")
    return pages


def compare_lifecycle(repo, root, after):
    before = published(repo)
    require(
        before.keys() == after.keys(), f"lifecycle routes changed {before.keys() ^ after.keys()}"
    )
    stats = {"html": len(after), "redirects": 0, "pinnedHeadings": 0, "errorPages": 0, "directFixes": 0}
    overrides = read_json(CATALOG / "redirects.json")["overrides"]
    for url, old in before.items():
        new = after[url]
        final, length = landing(before, url)
        target, hops = landing(after, url)
        require(final == target and hops <= 1, f"redirect destination changed or chained at {url}")
        if length:
            stats["redirects"] += 1
            require(hops == 1, f"alias became canonical {url}")
            if url in overrides:
                stats["directFixes"] += 1
                require(
                    target == overrides[url][1]
                    and "window.location.hash"
                    in (root / url.strip("/") / "index.html").read_text(),
                    f"legacy alias {url}",
                )
        elif url.lstrip("/") in ERRORS:
            stats["errorPages"] += 1
        else:
            require(new.canonical == old.canonical, f"changed canonical {url}")
            require(old.headings == new.headings, f"changed lifecycle headings at {url}")
            require(old.ids.issubset(new.ids), f"removed anchor at {url} {old.ids - new.ids}")
            stats["pinnedHeadings"] += len(new.headings)
    require(stats["directFixes"] == len(overrides), "untested redirect corrections")
    for path in ["CNAME", ".nojekyll", *[line[1:] + "index.json" for line in LINES]]:
        expected = git(repo, "cat-file", "blob", f"{LIFECYCLE['pages']}:{path}")
        require(expected == (root / path).read_bytes(), f"changed lifecycle file {path}")
    stats["sitemaps"] = {}
    for line in LINES:
        path = line[1:] + "sitemap.xml"
        expected = git(repo, "cat-file", "blob", f"{LIFECYCLE['pages']}:{path}")
        original = sitemap(expected)
        actual = sitemap((root / path).read_bytes())
        require(
            actual == original,
            f"changed sitemap {path} {sorted(actual.items() ^ original.items())[:3]}",
        )
        require(
            all(url in after and not after[url].redirect for url in actual),
            f"invalid sitemap link in {path}",
        )
        stats["sitemaps"][line] = len(actual)
    return stats


def sitemap(raw):
    result = {}
    for entry in ET.fromstring(raw):
        url = entry.findtext("{*}loc", "")
        require(url.startswith(HOST + "/"), f"unexpected sitemap URL {url}")
        route = url[len(HOST) :]
        require(route not in result, f"duplicate sitemap URL {route}")
        result[route] = entry.findtext("{*}lastmod", "")
    require(result, "empty sitemap")
    return result


def read_site(root):
    return {
        route(path.relative_to(root).as_posix()): Page(path.read_bytes())
        for path in sorted(root.rglob("*.html"))
    }


def inspect_site(site, root, documents):
    subprocess.run([sys.executable, site / "scripts/check-rendered-site.py", root], check=True)
    for path, doc in documents.items():
        if doc.redirect:
            require(landing(documents, path)[1] == 1, f"redirect chain {path}")
            continue
        if path.lstrip("/") in ERRORS:
            continue
        require(doc.canonical == HOST + path, f"incorrect canonical {path}")
        if path.startswith("/next/"):
            require(doc.noindex, f"indexable Next page {path}")
        require(doc.index_url, f"missing search at {path}")
        for href in [*doc.resources, doc.index_url]:
            local = internal(path, href)
            require(
                local and (root / local[0].lstrip("/")).is_file(), f"missing resource {path} {href}"
            )
