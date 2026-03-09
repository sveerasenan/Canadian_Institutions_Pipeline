"""
api/google_places.py - Google Places API client for fetching cultural institutions in Canada.

This module provides an alternative to Overpass API using Google Places API.
Google Places provides richer contact information and location data but requires
an API key and has usage quotas.

Usage requires a Google API key with Places API enabled, stored in secrets.toml.
"""
from __future__ import annotations

import logging
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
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
    BASE_DIR,
    CATEGORIES,
    CATEGORY_GOOGLE_PLACES,
    GOOGLE_PLACES_MAX_RETRIES,
    GOOGLE_PLACES_RADIUS,
    GOOGLE_PLACES_RETRY_BACKOFF,
    GOOGLE_PLACES_TIMEOUT,
    GOOGLE_PLACES_URL,
    LLM_TEST_MODE_LIMIT,
    PROVINCE_OSM_NAMES,
)
from models import RawOSMElement

logger = logging.getLogger(__name__)

# Province search locations - multiple cities per province for better coverage
# Using major cities since cultural institutions concentrate in populated areas
PROVINCE_SEARCH_LOCATIONS: dict[str, list[tuple[float, float, str]]] = {
    "Alberta": [
        (51.0447, -114.0719, "Calgary"),
        (53.5461, -113.4938, "Edmonton"),
        (51.0486, -113.9010, "Red Deer"),
        (49.6951, -112.8328, "Lethbridge"),
    ],
    "British Columbia": [
        (49.2827, -123.1207, "Vancouver"),
        (49.8951, -119.4960, "Kelowna"),
        (48.4284, -123.3656, "Victoria"),
        (53.9171, -122.7497, "Prince George"),
    ],
    "Manitoba": [
        (49.8951, -97.1384, "Winnipeg"),
        (49.8483, -99.9507, "Brandon"),
        (55.7435, -97.8563, "Thompson"),
        (50.1121, -96.0855, "Steinbach"),
    ],
    "New Brunswick": [
        (45.9636, -66.6431, "Fredericton"),
        (45.2733, -66.0633, "Saint John"),
        (46.0878, -64.7782, "Moncton"),
    ],
    "Newfoundland and Labrador": [
        (47.5615, -52.7126, "St. John's"),
        (48.9499, -54.5745, "Gander"),
        (48.3809, -58.4324, "Corner Brook"),
    ],
    "Northwest Territories": [
        (62.4540, -114.3718, "Yellowknife"),
        (68.3511, -133.7429, "Inuvik"),
    ],
    "Nova Scotia": [
        (44.6488, -63.5752, "Halifax"),
        (46.1351, -60.1831, "Sydney"),
        (45.0932, -64.3723, "Truro"),
    ],
    "Nunavut": [
        (63.7467, -68.5170, "Iqaluit"),
        (69.4486, -93.5127, "Cambridge Bay"),
    ],
    "Ontario": [
        (43.6532, -79.3832, "Toronto"),
        (45.4215, -75.6972, "Ottawa"),
        (43.0896, -79.0849, "Hamilton"),
        (43.4516, -80.4925, "Waterloo"),
        (42.9849, -81.2453, "London"),
        (46.4917, -80.9930, "Sudbury"),
        (48.3809, -89.2477, "Thunder Bay"),
    ],
    "Prince Edward Island": [
        (46.2382, -63.1311, "Charlottetown"),
        (46.4083, -63.7983, "Summerside"),
    ],
    "Quebec": [
        (45.5017, -73.5673, "Montreal"),
        (46.8139, -71.2080, "Quebec City"),
        (45.3781, -71.9270, "Sherbrooke"),
        (45.4972, -73.4502, "Laval"),
        (48.4284, -71.0649, "Saguenay"),
    ],
    "Saskatchewan": [
        (50.4452, -104.6189, "Regina"),
        (52.1332, -106.6700, "Saskatoon"),
        (50.0375, -110.6778, "Swift Current"),
    ],
    "Yukon": [
        (60.7212, -135.0568, "Whitehorse"),
        (64.0641, -139.4327, "Dawson City"),
    ],
}


def _load_google_api_key() -> str:
    """Load Google Places API key from secrets.toml."""
    secrets_path = BASE_DIR / "secrets.toml"
    if not secrets_path.exists():
        raise FileNotFoundError(
            f"Missing secrets.toml at {secrets_path}. "
            "Create it from 'secrets - sample.toml' and add your Google API key."
        )
    
    with open(secrets_path, "rb") as f:
        secrets = tomllib.load(f)
    
    api_key = secrets.get("google_places", {}).get("api_key")
    if not api_key:
        raise ValueError(
            "Missing [google_places] api_key in secrets.toml. "
            "Get a key from https://console.cloud.google.com/apis/credentials"
        )
    
    return api_key


def _get_api_key() -> str:
    """Get cached API key."""
    global _API_KEY_CACHE
    if _API_KEY_CACHE is None:
        _API_KEY_CACHE = _load_google_api_key()
    return _API_KEY_CACHE


_API_KEY_CACHE: str | None = None


def _post_places_search(
    location: tuple[float, float],
    place_type: str,
    keyword: str | None = None,
    radius: int = GOOGLE_PLACES_RADIUS,
) -> dict:
    """
    Send a single Google Places Nearby Search request.
    
    Parameters
    ----------
    location : (lat, lon) tuple
    place_type : Google Places API type (e.g. "museum", "art_gallery")
    keyword : Optional keyword filter
    radius : Search radius in meters
    """
    api_key = _get_api_key()
    
    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
        stop=stop_after_attempt(GOOGLE_PLACES_MAX_RETRIES),
        wait=wait_exponential(multiplier=GOOGLE_PLACES_RETRY_BACKOFF, min=2, max=60),
        reraise=True,
    )
    def _do_post() -> dict:
        url = f"{GOOGLE_PLACES_URL}/nearbysearch/json"
        params = {
            "location": f"{location[0]},{location[1]}",
            "radius": radius,
            "type": place_type,
            "key": api_key,
        }
        if keyword:
            params["keyword"] = keyword
        
        with httpx.Client(timeout=GOOGLE_PLACES_TIMEOUT) as client:
            resp = client.get(url, params=params)
            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", 30))
                logger.warning("Google Places rate-limited - sleeping %ds", retry_after)
                time.sleep(retry_after)
                raise httpx.HTTPError("429 Too Many Requests")
            resp.raise_for_status()
            return resp.json()
    
    return _do_post()


def _get_place_details(place_id: str) -> dict:
    """Fetch detailed information for a single place."""
    api_key = _get_api_key()
    
    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
        stop=stop_after_attempt(GOOGLE_PLACES_MAX_RETRIES),
        wait=wait_exponential(multiplier=GOOGLE_PLACES_RETRY_BACKOFF, min=2, max=60),
        reraise=True,
    )
    def _do_get() -> dict:
        url = f"{GOOGLE_PLACES_URL}/details/json"
        params = {
            "place_id": place_id,
            "fields": "name,formatted_address,geometry,website,formatted_phone_number,international_phone_number",
            "key": api_key,
        }
        
        with httpx.Client(timeout=GOOGLE_PLACES_TIMEOUT) as client:
            resp = client.get(url, params=params)
            resp.raise_for_status()
            return resp.json()
    
    return _do_get()


def _get_place_details_batch(place_ids: list[str], max_workers: int = 5) -> dict[str, dict]:
    """
    Fetch Place Details for multiple places concurrently.
    
    Parameters
    ----------
    place_ids : List of place IDs to fetch
    max_workers : Maximum number of concurrent requests (default: 5)
    
    Returns
    -------
    Dict mapping place_id to details result
    """
    results = {}
    
    def fetch_one(place_id: str) -> tuple[str, dict]:
        try:
            details = _get_place_details(place_id)
            return (place_id, details)
        except Exception as exc:
            logger.warning("Failed to fetch details for place_id %s: %s", place_id, exc)
            return (place_id, {"status": "ERROR"})
    
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(fetch_one, pid): pid for pid in place_ids}
        
        for future in as_completed(futures):
            place_id, details = future.result()
            results[place_id] = details
    
    return results


def _parse_place_to_element(place: dict, category: str, details: dict | None = None) -> RawOSMElement | None:
    """
    Convert a Google Places result to a RawOSMElement for compatibility
    with the existing pipeline converter.
    
    Parameters
    ----------
    place : Google Places API result (from Nearby Search)
    category : Institution category
    details : Optional Place Details response (if already fetched)
    """
    name = place.get("name")
    place_id = place.get("place_id", "")
    if not name:
        return None
    
    # Merge details if provided
    if details and details.get("status") == "OK":
        place = {**place, **details.get("result", {})}
    
    geometry = place.get("geometry", {})
    location = geometry.get("location", {})
    lat = location.get("lat")
    lon = location.get("lng")
    
    # Build tags dict to mimic OSM structure
    tags = {
        "name": name,
        "_category": category,
        "addr:full": place.get("formatted_address") or place.get("vicinity", ""),
    }
    
    # Add website if present
    if place.get("website"):
        tags["website"] = place["website"]
    
    # Add phone if present
    phone = place.get("formatted_phone_number") or place.get("international_phone_number")
    if phone:
        tags["phone"] = phone
    
    # Use place_id as OSM ID (prefixed to avoid collision)
    pseudo_osm_id = hash(place_id) & 0x7FFFFFFFFFFFFFFF  # Positive 63-bit int
    
    return RawOSMElement(
        osm_type="node",  # Treat all Google Places as nodes
        osm_id=pseudo_osm_id,
        lat=lat,
        lon=lon,
        tags=tags,
    )


def fetch_institutions(
    province: str,
    categories: list[str] | None = None,
    *,
    use_cache: bool = True,
    test_mode: bool = False,
) -> list[RawOSMElement]:
    """
    Fetch all institutions in *province* for the given *categories* using Google Places API.
    Searches multiple major cities per province for comprehensive coverage.
    Results are cached by (province, category) key with a 24-hour TTL.
    
    Parameters
    ----------
    province : Canadian province name
    categories : List of category names; None = all categories
    use_cache : Use sqlite cache for API responses
    test_mode : If True, limit API calls to fetch only enough for ~30 records
    """
    if province not in PROVINCE_SEARCH_LOCATIONS:
        raise ValueError(f"Unknown province: {province!r}")
    
    if categories is None:
        categories = CATEGORIES
    
    unknown = [c for c in categories if c not in CATEGORY_GOOGLE_PLACES]
    if unknown:
        raise ValueError(f"Unknown categories for Google Places: {unknown}")
    
    search_locations = PROVINCE_SEARCH_LOCATIONS[province]
    all_elements: list[RawOSMElement] = []
    
    for category in categories:
        cache_key = f"google:{province}::{category}"
        
        if use_cache:
            cached = get_cached(cache_key)
            if cached is not None:
                elements = [RawOSMElement(**e) for e in cached]
                logger.info("[CACHE] Google Places %s / %s -> %d records", province, category, len(elements))
                all_elements.extend(elements)
                
                # Early exit in test mode if cached data already exceeds limit
                if test_mode and len(all_elements) >= LLM_TEST_MODE_LIMIT:
                    logger.info(
                        "Test mode: cached data has %d records (>= %d limit), stopping early",
                        len(all_elements), LLM_TEST_MODE_LIMIT
                    )
                    break
                
                continue
        
        config = CATEGORY_GOOGLE_PLACES[category]
        place_types = config["types"]
        keywords = config.get("keywords", [])
        
        # Collect all places first (without details)
        all_places: list[dict] = []
        
        # Search each city/location in the province
        for lat, lon, city_name in search_locations:
            location = (lat, lon)
            
            # Search for each type
            for place_type in place_types:
                # Search with and without keywords
                search_configs = [(place_type, None)]
                if keywords:
                    for keyword in keywords:
                        search_configs.append((place_type, keyword))
                
                for ptype, keyword in search_configs:
                    logger.info(
                        "[API] Google Places: Fetching %s / %s in %s (type=%s, keyword=%s) ...",
                        province, category, city_name, ptype, keyword or "None"
                    )
                    
                    try:
                        result = _post_places_search(location, ptype, keyword)
                        
                        if result.get("status") == "OK":
                            places = result.get("results", [])
                            all_places.extend(places)
                            logger.info(
                                "[API] Google Places %s / %s in %s -> %d records",
                                province, category, city_name, len(places)
                            )
                        elif result.get("status") == "ZERO_RESULTS":
                            logger.debug(
                                "[API] Google Places %s / %s in %s -> 0 records",
                                province, category, city_name
                            )
                        elif result.get("status") == "REQUEST_DENIED":
                            error_msg = result.get("error_message", "No error details provided")
                            logger.error(
                                "Google Places API REQUEST_DENIED for %s/%s: %s\n"
                                "  → Enable Places API: https://console.cloud.google.com/apis/library/places-backend.googleapis.com\n"
                                "  → Enable Billing: https://console.cloud.google.com/billing",
                                province, category, error_msg
                            )
                        else:
                            error_msg = result.get("error_message", "")
                            logger.warning(
                                "Google Places returned status: %s for %s/%s in %s%s",
                                result.get("status"), province, category, city_name,
                                f" - {error_msg}" if error_msg else ""
                            )
                    
                    except Exception as exc:  # noqa: BLE001
                        logger.error(
                            "Google Places error for %s/%s in %s (type=%s, keyword=%s): %s",
                            province, category, city_name, ptype, keyword, exc
                        )
                    
                    time.sleep(0.5)  # Rate limiting
        
        # Batch fetch Place Details for all places
        if all_places:
            place_ids = [p["place_id"] for p in all_places if p.get("place_id")]
            logger.info(
                "[API] Fetching Place Details for %d places in %s / %s (concurrent batch)...",
                len(place_ids), province, category
            )
            
            details_map = _get_place_details_batch(place_ids, max_workers=5)
            
            # Convert places to elements with details
            category_elements: list[RawOSMElement] = []
            for place in all_places:
                place_id = place.get("place_id")
                details = details_map.get(place_id) if place_id else None
                element = _parse_place_to_element(place, category, details)
                if element:
                    category_elements.append(element)
        else:
            category_elements = []
        
        # Deduplicate by place ID (osm_id in our structure)
        seen_ids = set()
        unique_elements = []
        for elem in category_elements:
            if elem.osm_id not in seen_ids:
                seen_ids.add(elem.osm_id)
                unique_elements.append(elem)
        
        logger.info(
            "[DEDUP] Google Places %s / %s: %d -> %d unique records",
            province, category, len(category_elements), len(unique_elements)
        )
        
        if use_cache:
            set_cached(cache_key, [e.model_dump() for e in unique_elements])
        
        all_elements.extend(unique_elements)
        
        # Early exit in test mode if we have enough records
        if test_mode and len(all_elements) >= LLM_TEST_MODE_LIMIT:
            logger.info(
                "Test mode: fetched %d records (>= %d limit), stopping API calls early",
                len(all_elements), LLM_TEST_MODE_LIMIT
            )
            break
    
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
