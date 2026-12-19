"""M6 Accept 3 and the page's safety rules: initial weight ≤ 100 KB, nothing loaded from
outside, no inline scripts, and only the server's escaped `*_html` fields go into innerHTML.
scripts/page_weight.sh measures the same sum on a running server with curl."""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_api import AUTH, add_token
from test_srs import MORNING, seed_store

from recholl.api.app import create_app
from recholl.store.sqlite import SqliteStore

WEB = Path(__file__).parent.parent / "src" / "recholl" / "web"
PAGES = ("/login", "/today", "/history")
LIMIT = 100 * 1024


class Assets(HTMLParser):
    """The scripts and stylesheets a page loads, and any inline script body."""

    def __init__(self) -> None:
        super().__init__()
        self.urls: list[str] = []
        self.inline: list[str] = []
        self._in_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        found = dict(attrs)
        if tag == "script":
            self._in_script = True
            if found.get("src"):
                self.urls.append(found["src"])
        if tag == "link" and found.get("href"):
            self.urls.append(found["href"])

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in_script = False

    def handle_data(self, data: str) -> None:
        if self._in_script and data.strip():
            self.inline.append(data)


def imports(js: str) -> list[str]:
    """`import ... from "./x.js"` in a module, as a /static URL."""
    return [f"/static/{name}" for name in re.findall(r'from\s+"\./([\w.-]+)"', js)]


@pytest.fixture
def api(tmp_path: Path) -> TestClient:
    store: SqliteStore = seed_store(tmp_path / "db.sqlite3")
    add_token(store)
    return TestClient(create_app(store, clock=lambda: MORNING), headers=AUTH)


def page_weight(api: TestClient, page: str) -> dict[str, int]:
    """Bytes of the page and every asset it loads, as the browser fetches them first."""
    reply = api.get(page)
    assert reply.status_code == 200, page
    sizes = {page: len(reply.content)}
    found = Assets()
    found.feed(reply.text)
    queue = list(found.urls)
    while queue:
        url = queue.pop()
        if url in sizes:
            continue
        asset = api.get(url)
        assert asset.status_code == 200, url
        sizes[url] = len(asset.content)
        if url.endswith(".js"):
            queue += imports(asset.text)
    return sizes


@pytest.mark.parametrize("page", PAGES)
def test_accept3_initial_page_weight_is_at_most_100_kb(api: TestClient, page: str) -> None:
    sizes = page_weight(api, page)
    assert any(u.endswith(".css") for u in sizes) and any(u.endswith(".js") for u in sizes)
    assert sum(sizes.values()) <= LIMIT, sizes


def test_every_static_file_is_loaded_by_some_page(api: TestClient) -> None:
    loaded = set().union(*(page_weight(api, p) for p in PAGES))
    assert {f"/static/{f.name}" for f in (WEB / "static").iterdir()} <= loaded


def test_nothing_comes_from_outside_and_no_script_is_inline() -> None:
    files = [*(WEB / "pages").glob("*.html"), *(WEB / "static").iterdir()]
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"https?://|//[a-z0-9.-]+\.[a-z]{2,}/", text, re.I), path
        if path.suffix == ".html":
            found = Assets()
            found.feed(text)
            assert not found.inline, path
            assert all(u.startswith("/static/") for u in found.urls), path
            assert not re.search(r"\son[a-z]+\s*=", text, re.I), path  # no onclick= etc.
            assert "script-src 'self'" in text, path


def test_only_the_servers_escaped_html_goes_into_inner_html() -> None:
    js = {p.name: p.read_text(encoding="utf-8") for p in (WEB / "static").glob("*.js")}
    sinks = r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function"
    found = [(name, m.group()) for name, text in js.items() for m in re.finditer(sinks, text)]
    assert found == [("app.js", "innerHTML")]  # in `rich`
    calls = re.findall(r"(?<!function )\brich\(([^()]*)\)", "\n".join(js.values()))
    assert calls, "rich() is not used"
    for args in calls:  # a fixed class, then a server field ending in `html`
        assert re.fullmatch(r'"[\w ]*",\s*\w+\.\w*html', args.strip()), args
    assert "T[" not in "".join(js.values())  # texts are read as `T.<key>` (tests/test_i18n.py)
