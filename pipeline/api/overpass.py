"""
api/overpass.py - Overpass API client for fetching cultural institutions in Canada.

API Choice Rationale
--------------------
OpenStreetMap / Overpass was chosen over Google Places for the following reasons:
1. Free & no billing - No API key or credit card required.
2. Rich tag schema - OSM tags (tourism, historic, amenity) cleanly map to all
   seven requested categories; Google Places conflates many into generic types.
3. Bulk queries - A single Overpass query can return all matching nodes/ways/
   relations for an entire province in one round-trip; Google Places requires
   iterative Next-Page-Token pagination (max 60 results per search centre).
4. Canadian coverage - OSM has excellent community-maintained coverage of
   Canadian cultural institutions, especially outside major cities.
5. No rate-limit billing - Overpass has a fair-use policy without per-request cost;
   Google Places charges per request tier.

Trade-off: OSM contact/phone data is often sparse - addressed by the enrichment
stage that crawls the institution's own website.

Area query strategy
-------------------
Queries use name-based area lookup:
    area["name"="Manitoba"]["admin_level"="4"]->.searchArea;
This is safer than hardcoding relation IDs (which can change in OSM) and avoids
the +3_600_000_000 offset calculation that caused 0-result bugs previously.
"""
from __future__ import annotations

import logging
import time
from typing import Generator

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from api.cache import get_cached, set_cached
from config import (
    CATEGORIES,
    CATEGORY_OSM_TAGS,
    LARGE_PROVINCE_TIMEOUT,
    LLM_TEST_MODE_LIMIT,
    OVERPASS_MAX_RETRIES,
    OVERPASS_RETRY_BACKOFF,
    OVERPASS_TIMEOUT,
    OVERPASS_URL,
    PROVINCE_OSM_NAMES,
)
from models import RawOSMElement

logger = logging.getLogger(__name__)


def _post_overpass(query: str, timeout: int = OVERPASS_TIMEOUT) -> dict:
    """Send a single Overpass QL query and return the parsed JSON."""

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
        stop=stop_after_attempt(OVERPASS_MAX_RETRIES),
        wait=wait_exponential(multiplier=OVERPASS_RETRY_BACKOFF, min=2, max=60),
        reraise=True,
    )
    def _do_post() -> dict:
        with httpx.Client(timeout=timeout + 15) as client:
            resp = client.post(
                OVERPASS_URL,
                data={"data": query},
                headers={"User-Agent": "CanadianInstitutionsPipeline/1.0"},
            )
            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", 30))
                logger.warning("Overpass rate-limited - sleeping %ds", retry_after)
                time.sleep(retry_after)
                raise httpx.HTTPError(f"429 Too Many Requests")
            resp.raise_for_status()
            return resp.json()

    return _do_post()


def _province_timeout(province: str) -> int:
    return LARGE_PROVINCE_TIMEOUT.get(province, OVERPASS_TIMEOUT)


def _build_overpass_query(
    osm_name: str,
    tag_pairs: list[tuple[str, str]],
    timeout: int,
) -> str:
    """
    Build an Overpass QL query using name-based area selection.
    Uses area["name"="<osm_name>"]["admin_level"="4"] instead of hardcoded IDs.
    """

    def tag_filter(key: str, value: str) -> str:
        if value == "*":
            return f'["{key}"]'
        return f'["{key}"="{value}"]'

    union_parts: list[str] = []
    for key, value in tag_pairs:
        tf = tag_filter(key, value)
        union_parts.append(f"  node{tf}(area.searchArea);")
        union_parts.append(f"  way{tf}(area.searchArea);")
        union_parts.append(f"  relation{tf}(area.searchArea);")

    union_body = "\n".join(union_parts)
    safe_name = osm_name.replace('"', '\\"')

    return (
        f'[out:json][timeout:{timeout}];\n'
        f'area["name"="{safe_name}"]["admin_level"="4"]->.searchArea;\n'
        f"(\n"
        f"{union_body}\n"
        f");\n"
        f"out center tags;"
    )


def _build_botanical_query(osm_name: str, timeout: int) -> str:
    """Botanical gardens need BOTH leisure=garden AND garden:type=botanical."""
    safe_name = osm_name.replace('"', '\\"')
    return (
        f'[out:json][timeout:{timeout}];\n'
        f'area["name"="{safe_name}"]["admin_level"="4"]->.searchArea;\n'
        f"(\n"
        f'  node["leisure"="garden"]["garden:type"="botanical"](area.searchArea);\n'
        f'  way["leisure"="garden"]["garden:type"="botanical"](area.searchArea);\n'
        f'  relation["leisure"="garden"]["garden:type"="botanical"](area.searchArea);\n'
        f");\n"
        f"out center tags;"
    )


def _parse_elements(raw: dict, category: str) -> list[RawOSMElement]:
    results: list[RawOSMElement] = []
    for el in raw.get("elements", []):
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lon = el.get("lon") or (el.get("center") or {}).get("lon")
        tags = el.get("tags", {})
        if not tags.get("name"):
            continue
        results.append(
            RawOSMElement(
                osm_type=el["type"],
                osm_id=el["id"],
                lat=lat,
                lon=lon,
                tags={**tags, "_category": category},
            )
        )
    return results


def fetch_institutions(
    province: str,
    categories: list[str] | None = None,
    *,
    use_cache: bool = True,
    test_mode: bool = False,
) -> list[RawOSMElement]:
    """
    Fetch all institutions in *province* for the given *categories*.
    Queries Overpass using name-based area selection; results cached by
    (province, category) key with a 24-hour TTL.
    
    Parameters
    ----------
    province : Canadian province name
    categories : List of category names; None = all categories
    use_cache : Use sqlite cache for API responses
    test_mode : If True, limit API calls to fetch only enough for ~30 records
    """
    if province not in PROVINCE_OSM_NAMES:
        raise ValueError(f"Unknown province: {province!r}")

    if categories is None:
        categories = CATEGORIES

    unknown = [c for c in categories if c not in CATEGORY_OSM_TAGS]
    if unknown:
        raise ValueError(f"Unknown categories: {unknown}")

    osm_name = PROVINCE_OSM_NAMES[province]
    timeout = _province_timeout(province)
    all_elements: list[RawOSMElement] = []

    for category in categories:
        cache_key = f"{province}::{category}"

        if use_cache:
            cached = get_cached(cache_key)
            if cached is not None:
                elements = [RawOSMElement(**e) for e in cached]
                logger.info("[CACHE] %s / %s -> %d records", province, category, len(elements))
                all_elements.extend(elements)
                
                # Early exit in test mode if cached data already exceeds limit
                if test_mode and len(all_elements) >= LLM_TEST_MODE_LIMIT:
                    logger.info(
                        "Test mode: cached data has %d records (>= %d limit), stopping early",
                        len(all_elements), LLM_TEST_MODE_LIMIT
                    )
                    break
                
                continue

        tag_pairs = CATEGORY_OSM_TAGS[category]

        if category == "Botanical Gardens":
            query = _build_botanical_query(osm_name, timeout)
        else:
            query = _build_overpass_query(osm_name, tag_pairs, timeout)

        logger.info("[API] Fetching %s / %s ...", province, category)
        try:
            raw = _post_overpass(query, timeout)
        except Exception as exc:  # noqa: BLE001
            logger.error("Overpass error for %s/%s: %s", province, category, exc)
            continue

        elements = _parse_elements(raw, category)
        logger.info("[API] %s / %s -> %d records", province, category, len(elements))

        if use_cache:
            set_cached(cache_key, [e.model_dump() for e in elements])

        all_elements.extend(elements)
        
        # Early exit in test mode if we have enough records
        if test_mode and len(all_elements) >= LLM_TEST_MODE_LIMIT:
            logger.info(
                "Test mode: fetched %d records (>= %d limit), stopping API calls early",
                len(all_elements), LLM_TEST_MODE_LIMIT
            )
            break
        
        time.sleep(1.5)  # polite inter-request delay

    return all_elements


def iter_institutions(
    province: str,
    categories: list[str] | None = None,
    *,
    use_cache: bool = True,
    test_mode: bool = False,
) -> Generator[RawOSMElement, None, None]:
    """Generator variant - yields one RawOSMElement at a time."""
    yield from fetch_institutions(province, categories, use_cache=use_cache, test_mode=test_mode)
