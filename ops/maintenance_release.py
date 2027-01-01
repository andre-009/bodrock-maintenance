"""Approved static release paths, packaging and HTTPS checks."""
import hashlib
import io
import re
import sys
import time
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

APEX = "bodrockwebdesign.com"
WWW = "www.bodrockwebdesign.com"
FILES = ("index.html", "styles.css", "assets/bodrock-logo.png",
         "assets/icon.png", "assets/apple-touch-icon.png")
MAX_BYTES = 2 * 1024 * 1024
PNG = b"\x89PNG\r\n\x1a\n"


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = set()
        self.resources = set()

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        fields = dict(attrs)
        if tag == "img" and ("srcset" in fields or not fields.get("src")):
            raise ValueError("Use a local source for each image")
        if tag in {"img", "link"}:
            self.resources.add(fields.get("src") or fields.get("href"))


def validate(files):
    if set(files) != set(FILES) or not all(files.values()):
        raise ValueError("The release must contain the five approved nonempty files")
    if sum(map(len, files.values())) > MAX_BYTES:
        raise ValueError("The release is too large")
    html = files["index.html"].decode("utf-8")
    css = files["styles.css"].decode("utf-8")
    page = Page()
    page.feed(html)
    page.close()
    if not {"html", "title", "main", "h1"} <= page.tags:
        raise ValueError("The maintenance document has missing landmarks")
    if page.tags & {"script", "iframe", "form", "object", "embed", "base"}:
        raise ValueError("This release is for the standalone static maintenance page")
    if not page.resources <= set(FILES) - {"index.html"} or "styles.css" not in page.resources:
        raise ValueError("Use approved local stylesheets and images")
    if re.search(r"@import|url\s*\(", css, re.I):
        raise ValueError("This release uses self-contained CSS")
    for name in FILES[2:]:
        if not files[name].startswith(PNG):
            raise ValueError(f"Expected a PNG image at {name}")


def read_files(directory):
    result = {}
    for name in FILES:
        path = directory / name
        if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular file at {name}")
        if path.stat().st_size > MAX_BYTES:
            raise ValueError(f"File exceeds the release size limit: {name}")
        result[name] = path.read_bytes()
    return result


def read_archive(archive):
    if len(archive) > MAX_BYTES:
        raise ValueError("The archive is too large")
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        members = bundle.infolist()
        if sorted(member.filename for member in members) != sorted(FILES):
            raise ValueError("Unexpected, duplicate, or missing archive paths")
        if sum(member.file_size for member in members) > MAX_BYTES:
            raise ValueError("The expanded archive is too large")
        files = {name: bundle.read(name) for name in FILES}
    validate(files)
    return files


def package(source, destination):
    files = read_files(source)
    validate(files)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for name in FILES:
            bundle.writestr(name, files[name])
    return files


class SiteRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.hostname not in {APEX, WWW}:
            raise OSError("The site redirected outside approved HTTPS hosts")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def check_url(url, expected_url, content, run_id):
    request = Request(f"{url}?release={run_id}", headers={"Cache-Control": "no-cache"})
    with build_opener(SiteRedirects()).open(request, timeout=8) as response:
        if response.status != 200 or response.geturl().split("?", 1)[0] != expected_url:
            raise OSError("Unexpected HTTPS response or destination")
        if response.read(MAX_BYTES + 1) != content:
            raise OSError("The live bytes differ from the selected release")


def verify_site(files, run_id):
    origin = f"https://{WWW}/"
    checks = [(f"https://{APEX}/", origin, files["index.html"])]
    checks += [(origin + ("" if name == "index.html" else name),
                origin + ("" if name == "index.html" else name), files[name])
               for name in FILES]
    for url, expected, content in checks:
        for attempt in range(3):
            try:
                check_url(url, expected, content, run_id)
                print(f"HTTPS verified: {url} ({hashlib.sha256(content).hexdigest()})", flush=True)
                break
            except (OSError, TimeoutError):
                if attempt == 2:
                    raise
                time.sleep(2)


if __name__ == "__main__":
    package(Path(sys.argv[1]), Path(sys.argv[2]))
