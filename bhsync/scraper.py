"""Scrape every Bellhaven community from the operator's website.

The paginated directory is not the whole story: on the live site one community is only
linked from a homepage announcement. So instead of walking just the directory, we crawl
every internal page (bounded) and collect every /communities/<slug> detail link we see,
remembering where each one was found.
"""
from __future__ import annotations

import logging
import re
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Callable
from urllib.parse import urldefrag, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .normalize import map_care_types

log = logging.getLogger(__name__)

DETAIL_PATH = re.compile(r"^/communities/[a-z0-9][a-z0-9-]*/?$")
CITY_LINE = re.compile(r"^\s*(?P<city>.+?),\s*(?P<state>[A-Z]{2})\s+(?P<zip>\d{5}(?:-\d{4})?)\s*$")
MAX_PAGES = 300

Fetcher = Callable[[str], str]


@dataclass
class Location:
    slug: str
    url: str
    name: str
    street: str
    city: str
    state: str
    zip: str
    care_offerings: list[str]
    care_types: list[str]  # mapped to CRM picklist values
    phone: str = ""
    administrator: str = ""
    found_on: list[str] = field(default_factory=list)  # pages that link to it

    @property
    def in_directory(self) -> bool:
        return any(urlparse(p).path.rstrip("/") == "/communities" for p in self.found_on)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["in_directory"] = self.in_directory
        return d


@dataclass
class ScrapeResult:
    locations: list[Location]
    pages_crawled: int
    directory_count_claimed: int | None  # "N communities listed" on the directory page
    errors: list[str]


def http_fetcher(timeout: float = 20.0) -> Fetcher:
    session = requests.Session()
    session.headers["User-Agent"] = "bhsync/1.0 (CRM hygiene bot)"

    def fetch(url: str) -> str:
        resp = session.get(url, timeout=timeout)
        resp.raise_for_status()
        return resp.text

    return fetch


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_detail(html: str, url: str) -> Location:
    soup = BeautifulSoup(html, "html.parser")
    name = _clean(soup.find("h1").get_text())
    fields: dict[str, object] = {}
    dl = soup.find("dl", class_="detail")
    if dl is None:
        raise ValueError("no <dl class=detail> on page")
    for dt in dl.find_all("dt"):
        dd = dt.find_next_sibling("dd")
        if dd is not None:
            fields[_clean(dt.get_text()).lower()] = dd

    address_dd = fields.get("address")
    if address_dd is None:
        raise ValueError("no Address field")
    lines = [_clean(s) for s in address_dd.stripped_strings]
    if len(lines) < 2:
        raise ValueError(f"unexpected address format: {lines!r}")
    m = CITY_LINE.match(lines[-1])
    if not m:
        raise ValueError(f"unparseable city/state/zip line: {lines[-1]!r}")

    care_dd = fields.get("care offerings")
    offerings = [_clean(b.get_text()) for b in care_dd.find_all(class_="badge")] if care_dd else []

    def text(key: str) -> str:
        dd = fields.get(key)
        return _clean(dd.get_text()) if dd is not None else ""

    path = urlparse(url).path.rstrip("/")
    return Location(
        slug=path.rsplit("/", 1)[-1],
        url=url,
        name=name,
        street=" ".join(lines[:-1]),
        city=m.group("city"),
        state=m.group("state"),
        zip=m.group("zip")[:5],
        care_offerings=offerings,
        care_types=map_care_types(offerings),
        phone=text("phone"),
        administrator=text("administrator"),
    )


def scrape(site_url: str, fetch: Fetcher | None = None) -> ScrapeResult:
    fetch = fetch or http_fetcher()
    site_url = site_url.rstrip("/")
    host = urlparse(site_url).netloc

    queue = deque([f"{site_url}/", f"{site_url}/communities"])
    seen_pages: set[str] = set()
    detail_found_on: dict[str, list[str]] = {}
    claimed: int | None = None
    errors: list[str] = []

    # 1) crawl listing/navigation pages, collecting detail links
    while queue and len(seen_pages) < MAX_PAGES:
        url = queue.popleft()
        if url in seen_pages:
            continue
        seen_pages.add(url)
        try:
            html = fetch(url)
        except Exception as exc:  # noqa: BLE001 - record and keep crawling
            errors.append(f"{url}: {exc}")
            continue
        soup = BeautifulSoup(html, "html.parser")
        m = re.search(r"(\d+)\s+communities listed", soup.get_text())
        if m:
            claimed = int(m.group(1))
        for a in soup.find_all("a", href=True):
            link = urldefrag(urljoin(url, a["href"]))[0]
            parsed = urlparse(link)
            if parsed.netloc != host or parsed.path.startswith(("/api", "/crm")):
                continue
            if DETAIL_PATH.match(parsed.path):
                key = f"{site_url}{parsed.path.rstrip('/')}"
                detail_found_on.setdefault(key, [])
                if url not in detail_found_on[key]:
                    detail_found_on[key].append(url)
            elif link not in seen_pages:
                queue.append(link)

    # 2) fetch and parse every detail page
    locations: list[Location] = []
    for url in sorted(detail_found_on):
        try:
            loc = parse_detail(fetch(url), url)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{url}: {exc}")
            continue
        loc.found_on = detail_found_on[url]
        locations.append(loc)

    hidden = [l.name for l in locations if not l.in_directory]
    log.info("scraped %d locations from %d pages (directory claims %s); not in directory: %s",
             len(locations), len(seen_pages), claimed, hidden or "none")
    return ScrapeResult(locations, len(seen_pages), claimed, errors)
