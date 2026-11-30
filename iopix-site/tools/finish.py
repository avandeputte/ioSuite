"""After MkDocs: writes site/_redirects (Cloudflare Pages) for the old documentation addresses whose pages now live in
the ioSuite guide or under another name, and site/sitemap.xml listing the landing page, the privacy policy and every
documentation page."""
import pathlib
import re
import sys
import urllib.parse
import xml.sax.saxutils as x

SITE = pathlib.Path(__file__).resolve().parent.parent / "site"
GUIDE = "https://iosuite.iothing.net/docs"
MOVED = {
    "/docs/install/choosing/": "/docs/start/install/",
    "/docs/install/docker/": "/docs/start/install/",
    "/docs/install/proxmox/": "/docs/start/install/",
    "/docs/install/linux/": "/docs/start/install/",
    "/docs/install/setup-script/": "/docs/start/install/",
    "/docs/install/updating/": "/docs/start/install/#updates",
    "/docs/install/reverse-proxy/": f"{GUIDE}/run/reverse-proxy/",
    "/docs/admin/proxy-signin/": f"{GUIDE}/run/cloudflare/",
    "/docs/whats-new/": "/docs/",
}


def main():
    lines = [f"{old} {new} 301" for old, new in MOVED.items()]
    lines += [f"{old[:-1]} {new} 301" for old, new in MOVED.items()]
    (SITE / "_redirects").write_text("\n".join(lines) + "\n")
    urls = ["https://iopix.net/", "https://iopix.net/privacy/"]
    for p in sorted((SITE / "docs").rglob("index.html")):
        rel = p.parent.relative_to(SITE).as_posix()
        urls.append(f"https://iopix.net/{rel}/")
    body = "".join(f"  <url><loc>{x.escape(u)}</loc></url>\n" for u in urls)
    (SITE / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n'
                                      '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + body + "</urlset>\n")


def check_links():
    """Every link and picture inside the site must lead to a file of the site; stops the build otherwise."""
    bad = []
    for page in SITE.rglob("*.html"):
        for url in re.findall(r'(?:href|src)="([^"]+)"', page.read_text()):
            if re.match(r"^(https?:|mailto:|#|data:|javascript:)", url):
                continue
            path = urllib.parse.unquote(urllib.parse.urlparse(url).path)
            if not path:
                continue
            target = SITE / path.lstrip("/") if path.startswith("/") else page.parent / path
            if target.is_dir():
                target = target / "index.html"
            if not target.exists():
                bad.append(f"{page.relative_to(SITE)}: {url}")
    if bad:
        sys.exit("Links to nothing:\n" + "\n".join(bad))


if __name__ == "__main__":
    main()
    check_links()
