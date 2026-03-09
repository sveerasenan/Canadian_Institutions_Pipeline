"""
api/wikipedia.py - Wikipedia museum list scraper for Canadian provinces.

Each province has a dedicated Wikipedia page, e.g.:
  https://en.wikipedia.org/wiki/List_of_museums_in_Manitoba   (176+ entries)
  https://en.wikipedia.org/wiki/List_of_museums_in_Ontario
  ...

These per-province pages are far more complete than the general
"List of museums in Canada" page. They organise museums by city/region using
h2/h3 headings; the scraper collects ALL list-item entries on the page.

For the one province without a dedicated page (Nunavut), the general Canada
page is used and filtered by the Nunavut section.

Strategy
--------
1. GET the province-specific Wikipedia page.
2. Walk all <li> elements; skip navigation/TOC items by checking parent ids.
3. Extract name + Wikipedia article link for each museum.
4. Optionally look up each article via the Wikipedia action API to get
   coordinates and official website (fetch_wiki_details=True, slower).
5. Emit RawOSMElement objects with _source='wikipedia' that flow through the
   same convert → dedup → classify → enrich stages.
"""
from __future__ import annotations

import logging
import re
import time
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from config import (
    USER_AGENT,
    WIKIPEDIA_MUSEUMS_URL,
    WIKIPEDIA_PROVINCE_PAGES,
)
from models import RawOSMElement

logger = logging.getLogger(__name__)

_WIKI_API = "https://en.wikipedia.org/w/api.php"
_REQUEST_DELAY = 0.5   # seconds between requests (polite crawl)

# CSS ids/classes that indicate navigation chrome, not content
_SKIP_PARENT_IDS = {
    "toc", "mw-toc-heading", "mw-panel", "mw-head", "catlinks",
    "footer", "mw-navigation", "references", "reflist",
}


# ─────────────────────────────────────────────────────────────────────────────
# HTTP helpers
# ─────────────────────────────────────────────────────────────────────────────

def _fetch_html(url: str, client: httpx.Client) -> str | None:
    try:
        time.sleep(_REQUEST_DELAY)
        resp = client.get(url, follow_redirects=True, timeout=30)
        resp.raise_for_status()
        return resp.text
    except Exception as exc:  # noqa: BLE001
        logger.warning("Wikipedia fetch failed for %s: %s", url, exc)
        return None


def _wiki_article_data(title: str, client: httpx.Client) -> dict:
    """
    Query the Wikipedia action API for coordinates + official website.
    Returns dict with keys: lat, lon, website.
    """
    result: dict = {"lat": None, "lon": None, "website": ""}
    try:
        time.sleep(_REQUEST_DELAY)
        resp = client.get(
            _WIKI_API,
            params={
                "action": "query",
                "titles": title,
                "prop": "coordinates|extlinks",
                "format": "json",
                "cllimit": "1",
                "ellimit": "20",
                "redirects": "1",
            },
            timeout=15,
        )
        data = resp.json()
        pages = data.get("query", {}).get("pages", {})
        page = next(iter(pages.values()), {})

        coords = page.get("coordinates", [{}])
        if coords:
            result["lat"] = coords[0].get("lat")
            result["lon"] = coords[0].get("lon")

        skip_domains = ("wikipedia", "wikimedia", "facebook", "twitter",
                        "instagram", "youtube", "linkedin")
        for link in page.get("extlinks", []):
            href = link.get("*", "")
            if href.startswith("http") and not any(d in href for d in skip_domains):
                result["website"] = href
                break
    except Exception as exc:  # noqa: BLE001
        logger.debug("Wikipedia API error for '%s': %s", title, exc)
    return result


# ─────────────────────────────────────────────────────────────────────────────
# Per-province page parser
# ─────────────────────────────────────────────────────────────────────────────

def _is_nav_element(tag) -> bool:
    """Return True if *tag* lives inside a navigation/TOC/footer block."""
    for parent in tag.parents:
        pid = parent.get("id", "")
        pcls = " ".join(parent.get("class") or [])
        if pid in _SKIP_PARENT_IDS:
            return True
        if any(skip in pcls for skip in ("navbox", "reflist", "toc", "sidebar")):
            return True
    return False


def _scrape_province_page(
    html: str,
    province: str,
) -> list[dict]:
    """
    Extract all museum entries from a dedicated province Wikipedia page.

    Province pages use a sortable wikitable with columns such as:
      Name | Town/City | Region | Type | Summary
    The first column is always the museum name; the second column is the city.

    Falls back to ``<li>`` parsing for any page that does not contain a
    wikitable (rare in practice).

    Returns list of {"name", "wiki_title", "wiki_url", "city", "province"}.
    """
    soup = BeautifulSoup(html, "lxml")
    entries: list[dict] = []
    seen_names: set[str] = set()

    tables = soup.find_all("table", class_="wikitable")
    if tables:
        for table in tables:
            rows = table.find_all("tr")
            if not rows:
                continue

            # Detect column indices from the header row
            header_cells = rows[0].find_all(["th", "td"])
            name_col = 0
            city_col = 1
            for i, cell in enumerate(header_cells):
                txt = re.sub(r"\[.*?\]", "", cell.get_text()).strip().lower()
                if txt in ("name", "museum"):
                    name_col = i
                elif txt in ("town/city", "city", "location", "community",
                             "municipality", "locale"):
                    city_col = i

            for row in rows[1:]:
                cells = row.find_all(["td", "th"])
                if len(cells) <= name_col:
                    continue

                name_cell = cells[name_col]
                city_cell = cells[city_col] if len(cells) > city_col else None

                # Extract link (Wikipedia article) from name cell
                link = name_cell.find("a", href=True)
                if link:
                    raw_name = link.get_text(strip=True)
                    href: str = link["href"]
                    # Exclude category/special pages
                    if href.startswith("/wiki/") and ":" not in href[6:]:
                        wiki_title = href[6:].replace("_", " ")
                        wiki_url = "https://en.wikipedia.org" + href
                    elif href.startswith("http"):
                        wiki_title = ""
                        wiki_url = href
                    else:
                        wiki_title = ""
                        wiki_url = ""
                else:
                    raw_name = name_cell.get_text(strip=True)
                    wiki_title = ""
                    wiki_url = ""

                # Clean name: strip footnote markers and closed/defunct suffixes
                name = re.sub(r"\[.*?\]", "", raw_name).strip()
                name = re.sub(r"\s*[-–]\s*(closed|defunct|demolished).*$",
                              "", name, flags=re.I)
                name = re.sub(r"\s*\((closed|defunct|demolished)\)\s*$",
                              "", name, flags=re.I)
                name = name.strip()

                city = ""
                if city_cell:
                    city = re.sub(r"\[.*?\]", "", city_cell.get_text()).strip()

                if not name or len(name) < 3:
                    continue
                key = name.lower()
                if key in seen_names:
                    continue
                seen_names.add(key)

                entries.append({
                    "name":       name,
                    "wiki_title": wiki_title,
                    "wiki_url":   wiki_url,
                    "city":       city,
                    "province":   province,
                })
        return entries

    # ── Fallback: <li>-based parsing for any non-table page ──────────────────
    current_city = ""
    for tag in soup.find_all(["h2", "h3", "h4", "li"]):
        if tag.name in ("h2", "h3", "h4"):
            text = re.sub(r"\[.*?\]", "", tag.get_text()).strip()
            current_city = "" if text.lower() in (
                "contents", "see also", "references", "external links",
                "notes", "bibliography", "further reading", "edit",
            ) else text
            continue

        if _is_nav_element(tag):
            continue
        if tag.parent and tag.parent.name == "li":
            continue

        link = tag.find("a", href=True)
        if link:
            raw_name = link.get_text(strip=True)
            href = link["href"]
            if href.startswith("/wiki/"):
                wiki_title = href[6:].replace("_", " ")
                wiki_url = "https://en.wikipedia.org" + href
            elif href.startswith("http"):
                wiki_title = ""
                wiki_url = href
            else:
                continue
        else:
            raw_name = tag.get_text(strip=True)
            wiki_title = ""
            wiki_url = ""

        name = re.sub(r"\[.*?\]", "", raw_name).strip()
        name = re.sub(r"\s*[-–]\s*(closed|defunct|demolished).*$",
                      "", name, flags=re.I)
        name = re.sub(r"\s*\((closed|defunct|demolished)\)\s*$",
                      "", name, flags=re.I)
        name = name.strip()

        if not name or len(name) < 3:
            continue
        if name.lower() in ("see also", "references", "external links", "notes"):
            continue
        if wiki_url and "Category:" in wiki_url:
            continue

        key = name.lower()
        if key in seen_names:
            continue
        seen_names.add(key)
        entries.append({
            "name":       name,
            "wiki_title": wiki_title,
            "wiki_url":   wiki_url,
            "city":       current_city,
            "province":   province,
        })

    return entries


# ─────────────────────────────────────────────────────────────────────────────
# Fallback: general Canada page (for Nunavut)
# ─────────────────────────────────────────────────────────────────────────────

_PROVINCE_HEADING_MAP: dict[str, str] = {
    "alberta": "Alberta",
    "british columbia": "British Columbia",
    "manitoba": "Manitoba",
    "new brunswick": "New Brunswick",
    "newfoundland": "Newfoundland and Labrador",
    "newfoundland and labrador": "Newfoundland and Labrador",
    "northwest territories": "Northwest Territories",
    "nova scotia": "Nova Scotia",
    "nunavut": "Nunavut",
    "ontario": "Ontario",
    "prince edward island": "Prince Edward Island",
    "québec": "Quebec",
    "quebec": "Quebec",
    "saskatchewan": "Saskatchewan",
    "yukon": "Yukon",
}


def _scrape_general_page(html: str, target_province: str) -> list[dict]:
    """
    Parse the general 'List of museums in Canada' page and return
    entries for *target_province* only.
    """
    soup = BeautifulSoup(html, "lxml")
    entries: list[dict] = []
    seen_names: set[str] = set()
    in_target = False

    for tag in soup.find_all(["h2", "h3", "li"]):
        if tag.name in ("h2", "h3"):
            text = re.sub(r"\[.*?\]", "", tag.get_text()).strip().lower()
            mapped = _PROVINCE_HEADING_MAP.get(text)
            if mapped:
                in_target = (mapped == target_province)
            elif tag.name == "h2":
                in_target = False
            continue

        if not in_target:
            continue
        if _is_nav_element(tag):
            continue
        if tag.parent and tag.parent.name == "li":
            continue

        link = tag.find("a", href=True)
        if link:
            raw_name = link.get_text(strip=True)
            href = link["href"]
            if href.startswith("/wiki/"):
                wiki_title = href[6:].replace("_", " ")
                wiki_url = "https://en.wikipedia.org" + href
            else:
                wiki_title = ""
                wiki_url = href if href.startswith("http") else ""
        else:
            raw_name = tag.get_text(strip=True)
            wiki_title = ""
            wiki_url = ""

        name = re.sub(r"\[.*?\]", "", raw_name).strip()
        if not name or len(name) < 3:
            continue
        key = name.lower()
        if key in seen_names:
            continue
        seen_names.add(key)
        entries.append({"name": name, "wiki_title": wiki_title,
                        "wiki_url": wiki_url, "city": "", "province": target_province})

    return entries


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def fetch_wikipedia_museums(
    province: str | None = None,
    *,
    fetch_wiki_details: bool = False,
) -> list[RawOSMElement]:
    """
    Scrape the Wikipedia museum list for *province* (or all provinces if None).

    Per-province dedicated pages are used where available (12/13 provinces).
    Nunavut falls back to the general 'List of museums in Canada' page.

    Parameters
    ----------
    province           : Province name from config.PROVINCES, or None for all.
    fetch_wiki_details : If True, also query the Wikipedia API per article to
                         retrieve coordinates and official website. Slower
                         (~0.5 s per museum) but enriches the data.
    """
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"}
    target_provinces: list[str] = (
        [province] if province else list(WIKIPEDIA_PROVINCE_PAGES.keys())
    )

    all_elements: list[RawOSMElement] = []
    _id_counter = -1  # negative IDs distinguish Wikipedia records from OSM

    with httpx.Client(headers=headers, follow_redirects=True) as client:
        for prov in target_provinces:
            page_url = WIKIPEDIA_PROVINCE_PAGES.get(prov)

            if page_url:
                logger.info("[Wikipedia] Fetching %s → %s", prov, page_url)
                html = _fetch_html(page_url, client)
                if not html:
                    logger.warning("[Wikipedia] Could not fetch page for %s", prov)
                    continue
                entries = _scrape_province_page(html, prov)
            else:
                # Fallback to general Canada page (Nunavut)
                logger.info("[Wikipedia] %s: using general Canada page", prov)
                html = _fetch_html(WIKIPEDIA_MUSEUMS_URL, client)
                if not html:
                    continue
                entries = _scrape_general_page(html, prov)

            logger.info("[Wikipedia] %s → %d entries scraped", prov, len(entries))

            for entry in entries:
                lat, lon, website = None, None, ""

                if fetch_wiki_details and entry["wiki_title"]:
                    detail = _wiki_article_data(entry["wiki_title"], client)
                    lat = detail["lat"]
                    lon = detail["lon"]
                    website = detail["website"]

                all_elements.append(
                    RawOSMElement(
                        osm_type="node",
                        osm_id=_id_counter,
                        lat=lat,
                        lon=lon,
                        tags={
                            "name":         entry["name"],
                            "tourism":      "museum",
                            "_category":    "Museums",
                            "_source":      "wikipedia",
                            "_province":    prov,
                            "_city":        entry["city"],
                            "website":      website,
                            "wikipedia":    entry["wiki_url"],
                        },
                    )
                )
                _id_counter -= 1

    logger.info("[Wikipedia] Total extracted: %d museums", len(all_elements))
    return all_elements
