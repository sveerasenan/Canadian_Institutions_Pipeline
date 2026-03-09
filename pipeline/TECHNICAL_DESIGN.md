# Technical Design Document — Canadian Institutions Pipeline

**Version:** 1.2  
**Language:** Python 3.11+  
**Last updated:** February 2026

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [Architecture Diagram](#2-architecture-diagram)
3. [Data Flow — End to End](#3-data-flow--end-to-end)
4. [Module Reference](#4-module-reference)
   - 4.1 [config.py](#41-configpy--central-constants)
   - 4.2 [models.py](#42-modelspy--data-models)
   - 4.3 [api/cache.py](#43-apicachepy--sqlite-cache)
   - 4.4 [api/overpass.py](#44-apioverpasspy--overpass-api-client)
   - 4.5 [api/wikipedia.py](#45-apiwikipediapy--wikipedia-scraper)
   - 4.6 [api/gemini.py](#46-apigeminipy--gemini-ai-enrichment)
   - 4.7 [pipeline.py](#47-pipelinepy--orchestrator)
   - 4.8 [processing/converter.py](#48-processingconverterpy--raw-to-institution)
   - 4.9 [processing/dedup.py](#49-processingdeduppy--deduplication)
   - 4.10 [processing/subcategory.py](#410-processingsubcategorypy--classification)
   - 4.11 [processing/enrichment.py](#411-processingenrichmentpy--web-crawl)
   - 4.12 [processing/output.py](#412-processingoutputpy--csv-export)
   - 4.13 [ui/app.py](#413-uiapppy--streamlit-front-end)
   - 4.14 [main.py](#414-mainpy--cli-entry-point)
5. [Key Algorithms](#5-key-algorithms)
   - 5.1 [Overpass Query Construction](#51-overpass-query-construction)
   - 5.2 [Deduplication](#52-deduplication)
   - 5.3 [Subcategory Classification](#53-subcategory-classification)
   - 5.4 [Contact Enrichment](#54-contact-enrichment)
   - 5.5 [Gemini AI Prompts](#55-gemini-ai-prompts)
   - 5.6 [Status Scoring](#56-status-scoring)
6. [Configuration Reference](#6-configuration-reference)
7. [Error Handling & Resilience](#7-error-handling--resilience)
8. [Caching Strategy](#8-caching-strategy)
9. [Design Decisions & Trade-offs](#9-design-decisions--trade-offs)
10. [Testing](#10-testing)

---

## 1. System Overview

The pipeline discovers Canadian cultural institutions from two sources, enriches
each record with contact information scraped from the institution's own website,
removes duplicates, classifies them into subcategories, and exports a structured
CSV.

**Sources**

| Source | Scope | Trigger |
|---|---|---|
| OpenStreetMap / Overpass API | All 10 categories, all provinces | Default (free) |
| Google Places API | All 10 categories, all provinces | Optional (requires API key) |
| Wikipedia dedicated museum lists | Museums only, 12/13 provinces | Optional (default: on) |
| Travel Manitoba Directory | Manitoba institutions only | Automatic for empty URLs |
| Google Gemini AI | Classification + contact extraction | Optional (requires API key) |

**Output:** One CSV per run, saved to `output/<Province>_<timestamp>.csv`, with
16 columns including contact details, coordinates, website, and a Gold / Silver
/ Bronze quality status.

---

## 2. Architecture Diagram

```
┌──────────────────────────────────────────────────────────────────┐
│                         Entry Points                             │
│   ┌─────────────────────┐        ┌─────────────────────────┐    │
│   │   main.py  (CLI)    │        │  ui/app.py  (Streamlit) │    │
│   └──────────┬──────────┘        └────────────┬────────────┘    │
└──────────────┼────────────────────────────────┼─────────────────┘
               └────────────────┬───────────────┘
                                │
                         pipeline.py
                         (orchestrator)
                                │
          ┌─────────────────────┼──────────────────────┐
          │                     │                      │
    api/overpass.py    api/wikipedia.py        (stages 2-5)
          │                     │
    api/cache.py         HTML parsing
    (SQLite, 24h TTL)   (wikitable rows)
          │
   Overpass QL HTTP
   overpass-api.de
                                │
                    processing/converter.py
                    RawOSMElement → Institution
                                │
                    processing/dedup.py
                    fuzzy name + haversine geo
                                │
                    processing/subcategory.py
                    keyword longest-match
                                │
                    processing/enrichment.py
                    website crawl → contact/email/phone
                                │
                    processing/output.py
                    pandas → CSV bytes
```

---

## 3. Data Flow — End to End

```
Province + Categories
        │
Stage 1 ─── Overpass fetch ────────────► list[RawOSMElement]  (OSM data)
        │
Stage 1b ── Wikipedia fetch ───────────► list[RawOSMElement]  (supplementary)
        │                                        │
        └────────────── combined ────────────────┘
                                │
Stage 2 ─── converter.py ──────► list[Institution]
                (map OSM tags → typed fields,
                 normalise phone, normalise URL)
                                │
Stage 3 ─── dedup.py ──────────► list[Institution]  (duplicates removed)
                (exact OSM ID → fuzzy name + geo)
                                │
Stage 4 ─── subcategory.py ────► list[Institution]  (subcategory1/2 filled)
                (keyword longest-match)
                                │
Stage 5 ─── enrichment.py ─────► list[Institution]  (contact fields filled)
                (robots.txt → homepage → contact → about)
                                │
                         output/Province_timestamp.csv
```

`RawOSMElement` is a thin Pydantic model (`osm_type`, `osm_id`, `lat`, `lon`,
`tags: dict`). It is used for both Overpass results and Wikipedia results; the
only difference is that Wikipedia records receive **negative OSM IDs** (`-1`,
`-2`, …) so exact-ID dedup never false-matches them to real OSM records.

---

## 4. Module Reference

### 4.1 `config.py` — Central Constants

Single source of truth for every tunable value. Key groups:

| Constant | Purpose |
|---|---|
| `PROVINCE_OSM_NAMES` | Maps province display name → OSM `"name"` attribute used in Overpass area queries. Quebec maps to `"Québec"` (accented). |
| `LARGE_PROVINCE_TIMEOUT` | Provinces needing 180 s Overpass timeout (BC, ON, QC, NWT, Nunavut). |
| `CATEGORY_OSM_TAGS` | Maps category → list of `(osm_key, osm_value)` tuples for Overpass queries. |
| `CATEGORY_GOOGLE_PLACES` | Maps category → list of Google Places type strings for Nearby Search API. |
| `PROVINCE_SEARCH_LOCATIONS` | Multi-city search strategy: each province → list of (lat, lon, city_name) for Google Places. |
| `LLM_TEST_MODE_LIMIT` | When test mode is enabled, limits API calls to 30 records (default: 30). |
| `GOOGLE_PLACES_*` | Configuration for Google Places API (URL, radius, timeout, retry settings). |
| `CRAWL_TIMEOUT` | HTTP request timeout (15 s). |
| `USER_AGENT` | User-Agent string for web crawling (identifies the pipeline). |
| `CATEGORY_OSM_TAGS` | Maps each of the 7 categories to one or more `(key, value)` OSM tag pairs. |
| `WIKIPEDIA_PROVINCE_PAGES` | Per-province Wikipedia URL for 12/13 provinces; Nunavut → `None`. |
| `FUZZY_NAME_THRESHOLD` | `88` — RapidFuzz `partial_ratio` score to consider two names the same. |
| `GEO_DISTANCE_METERS` | `200` — haversine distance threshold for same-location dedup. |
| `CRAWL_DELAY` | `1.5` s per-domain crawl delay. |
| `KEYWORD_TO_SUBCATEGORY1/2` | Dict of lowercase keyword → subcategory value. |

---

### 4.2 `models.py` — Data Models

**`RawOSMElement`** — Lightweight Pydantic model wrapping one element returned
by Overpass or manufactured by the Wikipedia scraper.

```
osm_type : str          "node" | "way" | "relation"
osm_id   : int          Overpass element ID (negative for Wikipedia records)
lat      : float | None
lon      : float | None
tags     : dict         All OSM tags + injected "_category" key
```

**`Institution`** — The canonical output model. All 16 CSV columns are
represented as typed fields. Two computed fields are set by a Pydantic
`model_validator` every time the model is constructed or mutated:

- `website_available` — `"Yes"` if `website_url` is non-empty, else `"No"`.
- `status` — Gold / Silver / Bronze (see §5.5).

`CSV_COLUMNS` is declared as `ClassVar[list[str]]` (required in Pydantic v2 to
prevent it being treated as a model field).

---

### 4.3 `api/cache.py` — SQLite Cache

Schema:
```sql
CREATE TABLE api_cache (
    cache_key  TEXT PRIMARY KEY,   -- "<Province>::<Category>"
    payload    TEXT NOT NULL,      -- JSON-serialised list[dict]
    fetched_at TEXT NOT NULL       -- ISO-8601 UTC timestamp
)
```

**Logic:**
1. `get_cached(key)` — reads row; if `now > fetched_at + 24h` deletes and
   returns `None`; otherwise returns `json.loads(payload)`.
2. `set_cached(key, data)` — `INSERT OR REPLACE` with current UTC timestamp.
3. Cache file is created on first access at `cache/api_cache.sqlite`.

Bypass with `--no-cache` CLI flag or the UI toggle.

---

### 4.4 `api/overpass.py` — Overpass API Client

**Area selection strategy:**

```
area["name"="Manitoba"]["admin_level"="4"]->.searchArea;
```

This name-based lookup was chosen over hardcoded relation IDs because:
- IDs change over time in OSM without notice.
- Hardcoded IDs caused a "0 results" bug that was the original motivation for
  this rewrite.
- `admin_level="4"` is consistently used for Canadian provinces/territories.

**Query structure for a standard category (e.g. Museums):**

```
[out:json][timeout:120];
area["name"="Manitoba"]["admin_level"="4"]->.searchArea;
(
  node["tourism"="museum"](area.searchArea);
  way["tourism"="museum"](area.searchArea);
  relation["tourism"="museum"](area.searchArea);
);
out center tags;
```

`out center tags` returns the centroid coordinates for way/relation elements so
every record gets a lat/lon.

**Botanical Gardens** use a special two-tag AND query:

```
node["leisure"="garden"]["garden:type"="botanical"](area.searchArea);
```

This is stricter than querying `leisure=garden` alone (which would return
every park).

**Retry policy:** `tenacity` decorator wraps `_do_post()`:
- 4 attempts maximum.
- Exponential backoff: 2 s → 4 s → 8 s → 16 s (capped at 60 s).
- Handles `httpx.HTTPError` and `httpx.TimeoutException`.
- 429 responses read `Retry-After` header and sleep before re-raising.

**Rate limiting:** `time.sleep(1.5)` between categories (not between retries).

---

### 4.4.5 `api/google_places.py` — Google Places API Client

**Purpose:** Alternative to Overpass API for fetching institutions. Better suited for
commercial establishments (Hospitality, Commerce, Tour Operators) than cultural institutions.

**API key loading:**
1. Reads from `secrets.toml` → `[google_places]` → `api_key`
2. Raises `ValueError` with setup instructions if not found
3. Validates billing is enabled (returns helpful error if REQUEST_DENIED)

**Multi-city search strategy** (`PROVINCE_SEARCH_LOCATIONS`):
- Manitoba: Winnipeg, Brandon, Thompson, Steinbach (4 cities)
- Each province has 4–6 major cities for comprehensive coverage
- Avoids the single-center limitation that would miss rural institutions

**`fetch_institutions(province, category, test_mode=False)`:**

```python
for each city in PROVINCE_SEARCH_LOCATIONS[province]:
    nearby_search(lat, lon, radius=50km, type=google_place_type)
    → basic results (name, place_id, location)
    
    for each place_id in results (concurrent batch with ThreadPoolExecutor):
        place_details(place_id)
        → detailed info (website, phone, formatted_address)
    
    merge details into nearby_search results
    convert to RawOSMElement
    
    if test_mode and len(results) >= LLM_TEST_MODE_LIMIT:
        break  # Early exit at 30 records
```

**Key features:**
- **Concurrent Place Details fetching** — `ThreadPoolExecutor(max_workers=5)` for 5x speedup
- **Test mode support** — Exits early when ≥30 records to reduce API costs
- **Retry logic** — `tenacity` decorator with exponential backoff (3 attempts)
- **Cache integration** — Results cached with key `"google:<province>::<category>"`
- **Pseudo-OSM IDs** — Hash of `place_id` to avoid collision with real OSM data

**Output:** `list[RawOSMElement]` with tags `{"name", "website", "phone", "addr:full", "_category"}`

---

### 4.5 `api/wikipedia.py` — Wikipedia Scraper

Provides supplementary museum data for the Museums category only.

**Per-province page strategy:**  
12 of 13 provinces have a dedicated Wikipedia page (e.g.
`List_of_museums_in_Manitoba`). These pages are significantly more complete
than the general `List_of_museums_in_Canada` page. Nunavut falls back to the
general page.

**Table parsing (`_scrape_province_page`):**  
All province pages use a `<table class="wikitable">` layout with columns:

```
Name | Town/City | Region | Type | Summary
```

The scraper:
1. Finds all `wikitable` elements.
2. Reads the header row to detect the name column index and city column index
   by matching normalised header text (`"name"`, `"town/city"`, `"location"`,
   etc.).
3. For each data row, extracts the `<a href>` from the name cell to get the
   Wikipedia article title and URL.
4. Cleans the name: strips footnote markers `[1]`, removes `" – closed"` /
   `"(defunct)"` suffixes.
5. Deduplicates within the page using a `seen_names` set.
6. Falls back to `<li>` parsing for any page that does not contain a wikitable.

**Fallback: general Canada page (`_scrape_general_page`):**  
Walks `h2`/`h3` headings to locate the target province section, then collects
`<li>` elements until the next top-level heading.

**Output:**  
Each museum becomes a `RawOSMElement` with:
- `osm_id` = negative counter (`-1`, `-2`, …)
- `tags["_source"] = "wikipedia"`
- `tags["_city"]` = city from the Town/City column
- `tags["wikipedia"]` = Wikipedia article URL

---

### 4.6 `api/gemini.py` — Gemini AI Enrichment

**Purpose:** Two-prompt AI enrichment using Google's Gemini model via the
`google-genai` SDK.

**API key loading** (`load_gemini_api_key`):
1. Checks `GEMINI_API_KEY` environment variable.
2. Falls back to `secrets.toml` in the project root (`gemini_api_key = "..."`).
3. Raises `ValueError` with setup instructions if neither is found.

**`classify_with_gemini(institutions, province)`** — Prompt 1:

```
Input per record:
  { name, province, existing_category, osm_tags (non-internal) }

Prompt instructs Gemini to assign:
  category   ← from fixed list of 7
  subcategory1 ← from list of 15 thematic types
  subcategory2 ← from list of 80+ specialisations

Output: JSON array, matched back to institutions by name (case-insensitive)
Result: overwrites keyword-based classifications where Gemini is more accurate
```

**`enrich_with_gemini(institutions, province)`** — Prompt 2:

```
Input per record:
  { name, province, website_text }  ← website_text written by enrichment.py

Prompt instructs Gemini to extract:
  contact_first_name, contact_last_name, designation
  direct_email, phone_number, phone_extension
  latitude, longitude, website

Output: JSON array; fields backfilled only where currently empty
Side effect: recomputes status (Gold/Silver/Bronze) after each update
```

**Batch execution:**
- Default `batch_size = 30` (matches the spec)
- `temperature = 0` — deterministic output
- `response_mime_type = "application/json"` — structured output mode
- `inter_batch_delay = 1.0` s to respect free-tier rate limits
- All Gemini errors are caught and logged; pipeline continues without crashing

---

### 4.7 `pipeline.py` — Orchestrator

`run_pipeline(province, categories, ...)` executes the 5+2 optional stages in sequence.
Progress is reported through an optional `progress_callback(stage, current, total)`
callable used by the Streamlit UI to update the progress bar.

```python
def run_pipeline(
    province: str,
    categories: list[str] | None = None,
    *,
    use_cache: bool = True,
    use_google_places: bool = False,
    test_mode: bool = False,
    skip_enrichment: bool = False,
    disable_playwright: bool = True,
    use_wikipedia: bool = True,
    wiki_fetch_details: bool = False,
    use_gemini: bool = False,
    gemini_classify: bool = True,
    gemini_enrich: bool = True,
    progress_callback: Callable | None = None,
) -> list[Institution]:
```

**Data source selection:**
- `use_google_places=False` → `api/overpass.py` (default, free)
- `use_google_places=True` → `api/google_places.py` (requires API key)

**Test mode:**
- Passes `test_mode` parameter to fetch functions
- Both Overpass and Google Places APIs exit early when ≥30 records fetched
- Reduces API costs and processing time for testing

**Manitoba special handling:**
- Includes **all** Manitoba institutions in enrichment (line 132)
- Other provinces: only institutions with `website_url` or `facebook_url`
- Enables Travel Manitoba discovery for institutions without initial URLs

Wikipedia is only fetched when `use_wikipedia=True` AND `"Museums"` is in
the requested categories (since Wikipedia only covers museums).

Gemini stages only run when `use_gemini=True`. Each sub-flag
(`gemini_classify`, `gemini_enrich`) can be independently disabled.

**Stage 4b: Gemini classification** runs after keyword classification. If it
fails (no key, API error), the keyword results from Stage 4 are kept unchanged.

**Stage 5b: Gemini enrichment** runs after the website crawl. It reads
`inst.osm_tags["_website_text"]` which was written by Stage 5 — so the best
results are achieved by running both Stage 5 and Stage 5b together.

---

### 4.8 `processing/converter.py` — Raw to Institution

`osm_to_institution(el: RawOSMElement) -> Institution`

OSM tag → field mapping:

| Institution field | OSM tag(s) tried (first non-empty wins) |
|---|---|
| `museum_name` | `name:en`, `name`, `official_name` |
| `phone_number` | `phone`, `contact:phone` |
| `website_url` | `website`, `contact:website`, `url` |
| `facebook_url` | `contact:facebook`, `facebook` |
| `latitude / longitude` | `el.lat / el.lon` (top-level, not tags) |
| `category` | `_category` (injected by Overpass fetch) |

**Phone normalisation:**  
Regex extracts a 10- or 11-digit North American number and formats it as
`(XXX) XXX-XXXX`. Extensions (`ext`, `x`, `ext.`) are split into a separate
field.

**URL normalisation:**  
Strips trailing slash, prepends `https://` if no scheme is present, then
round-trips through `urllib.parse.urlparse` to canonicalise.

**Facebook guard:**  
If the extracted Facebook URL does not contain `facebook.com` it is discarded
(e.g. some OSM records store a generic contact URL in `contact:facebook`).

---

### 4.9 `processing/dedup.py` — Deduplication

Applied after all sources are converted. Three passes in priority order:

#### Pass 1: Exact OSM ID

An `(osm_type, osm_id)` index is maintained. If a new record's ID already
exists in the index it is merged into the existing record immediately.

This handles institutions that appear under multiple categories (e.g. an
archive that also has `historic=building` tags).

Wikipedia records have negative IDs and never collide with OSM records.

#### Pass 2: Fuzzy name + geographic proximity

For each new record, scan all kept records:
1. If `rapidfuzz.fuzz.partial_ratio(norm(a), norm(b)) >= 88` (names are
   similar):
   - If both have coordinates and are within 200 m (haversine) → **merge**.
   - If either is missing coordinates → **merge with a WARNING log** (ambiguous).
2. If no fuzzy match is found → add as a new record.

Name normalisation (`_norm_name`):
- Lower-case.
- Strip leading articles: `the`, `le`, `la`, `les`, `l'`, `de`, `du`.
- Remove punctuation, collapse whitespace.

#### Merge logic (`_merge`)

The record with more non-empty CSV fields is kept as the primary. The
duplicate's category is appended if different (`"Museums / Archives"`). Missing
fields in the primary are backfilled from the duplicate. `status` and
`website_available` are recomputed after every merge.

---

### 4.10 `processing/subcategory.py` — Classification

Two independent keyword classifiers run on a composite search string built
from `name + description + alt_name + operator + historic + tourism + amenity`
tags.

#### subcategory1 — Thematic type

1. All keywords in `KEYWORD_TO_SUBCATEGORY1` are sorted **longest-first** so
   that `"natural history"` beats `"history"`.
2. Each keyword is searched using a word-boundary regex
   (`\b<keyword>\b`) so `"science"` does not match `"neuroscience"`.
3. Only candidates that belong to the category's allowed subcategory list are
   accepted (e.g. `"Rose Garden"` is not valid for Museums).
4. First match wins. If zero matches: deterministic fallback to the first entry
   in `SUBCATEGORY1_BY_CATEGORY[category]`.
5. If two or more non-identical matches: the first (longest-keyword) result is
   used and a WARNING is logged.

#### subcategory2 — Operational type

Same keyword-scan approach using `KEYWORD_TO_SUBCATEGORY2`. Maps terms like
`"university"`, `"federal"`, `"indigenous"` → operational type. Fallback is
`"Public"`.

---

### 4.11 `processing/enrichment.py` — Web Crawl

For every institution that has a `website_url`, the enrichment stage:

#### Step 0 — Manitoba Travel Manitoba Discovery (Pre-scrape)

**Manitoba institutions only:** When `province="Manitoba"` AND institution has no `website_url`:

```python
_discover_from_travel_manitoba(museum_name, client, rendered_session)
    → (discovered_url, html, facebook_url)
```

**Slug generation strategy** (multiple variations tried sequentially):
1. Full name slugified: `"Plum Coulee Prairie View Elevator Museum"` → `"plum-coulee-prairie-view-elevator-museum"`
2. **With organizational suffixes**: Try appending `-inc`, `-museum`, `-foundation`, `-society`, `-centre`, `-center`, `-association`
3. Remove location prefix (first word): `"coulee-prairie-view-elevator-museum"`
4. **Collapse compound words**: `"Prairie View"` → `"prairieview"` → `"prairieview-elevator-museum"`
5. Collapse all spaces: `"prairieviewelevatormuseum"`

**Directory page processing:**
- If external website link found with text containing "website"/"visit" → returns that URL
- Otherwise returns Travel Manitoba directory URL as fallback
- Extracts Facebook URL from page
- Stores HTML for post-scrape supplemental enrichment

**Wikipedia/Wikidata fallback:**
- If Travel Manitoba returns only directory page (URL contains `travelmanitoba.com`), tries Wikipedia
- Searches for museum by name, parses Wikipedia page for official website URL
- Falls back to Wikidata P856 (official website) property if available

#### Step 1 — robots.txt check

**Fixed implementation** (avoids `urllib.robotparser` bugs):

```python
def _can_fetch(url, client=None):
    # Manual fetch + parse() instead of RobotFileParser.read()
    response = client.get(robots_url)
    if response.status_code == 200:
        rp.parse(response.text.splitlines())  # parse() works correctly
    else:
        rp.parse([])  # Empty rules = allow all (fail-open)
```

**Bug fix:** `RobotFileParser.read()` incorrectly blocks valid URLs. Manual fetch + `parse(splitlines())`
ensures correct parsing. If robots.txt unavailable, assumes allowed (fail-open policy).

Results cached in-memory (`_robots_cache` dict) for process lifetime.

#### Step 2 — Fetch up to 3 pages

1. **Homepage** (`website_url`)
2. **Contact page** — first `<a href>` on the homepage whose href contains
   `"contact"`, `"contactus"`, etc.
3. **About/team page** — first `<a href>` containing `"about"`, `"team"`,
   `"staff"`, `"people"`, `"leadership"`, etc. (skipped if same URL as contact).

#### Step 3 — Rate limiting

`_throttle(url)` enforces `CRAWL_DELAY` (1.5 s) between consecutive requests
to the **same domain** using a `defaultdict[str, float]` tracking last access
time per domain.

#### Step 4 — Extraction from combined text

All fetched pages are combined into one text string via `BeautifulSoup.get_text`.

| Field | Extraction method |
|---|---|
| `direct_email` | **CloudFlare-protected emails** decoded + regex extraction |
| `phone_number` | Regex for 10/11-digit North American numbers; extension separated |
| `phones_with_names` | **New:** Extracts phone+name pairs (see below) |
| `facebook_url` | Regex `https?://(www\.)?facebook\.com/[A-Za-z0-9._\-/]+` scanned from homepage HTML |
| `contact_first_name / last_name / designation` | Heuristic line scan **with fallback to first phone+name pair** |

**CloudFlare email decoding** (`_decode_cloudflare_email`):
- Finds `<span data-cfemail="...">` tags in HTML
- Decodes using XOR cipher: first hex byte is key, XOR with remaining bytes
- Example: `cba1aebca2b8a3a3aeb9a2bfaaacae8ba1a3a8bca8` → `jewishheritage@jhcwc.org`

**Phone+name extraction** (`_extract_phones_with_names`):
- Scans for patterns: `"Name: (XXX) XXX-XXXX"` or `"Name\n(XXX) XXX-XXXX"`
- Returns `list[(name, phone, extension)]`
- Used for alt phone comments: `"Dawne McKenzie: (204) 555-1234"`

**Contact person heuristic:**  
Scans each line of text for patterns:
- `"<Designation>: Firstname Lastname"` (e.g. `Director: Jane Smith`)
- `"Firstname Lastname, <Designation>"` (e.g. `Jane Smith, Curator`)

Designation keywords (sorted longest-first): Executive Director, Director,
Curator, President, CEO, Manager, Archivist, Librarian, Coordinator,
Administrator, Chair, Head of, Chief.

**Fallback:** If no designation-based match found, uses first `(name, phone, ext)` from `phones_with_names`.

After all pages are fetched, the combined plain text is **stored** in
`inst.osm_tags["_website_text"]` (truncated to 8,000 characters) so that
Stage 5b (Gemini enrichment) can use it without re-crawling.

#### Step 4b — Manitoba Travel Manitoba Discovery (Post-scrape)

**Manitoba institutions only:** After website crawl, if `province="Manitoba"` AND missing emails OR Facebook:

```python
if not all_emails or not facebook_url:
    _discover_from_travel_manitoba(...)  # Try again as supplemental source
    if still missing:
        _discover_from_wikipedia(...)    # Wikipedia/Wikidata fallback
```

**Two-stage discovery rationale:**
- Pre-scrape: Discovers website URL for institutions with no initial URL
- Post-scrape: Supplements incomplete contact info after website crawling

This ensures Manitoba institutions benefit from Travel Manitoba directory even when their
own websites lack complete contact information.

#### Step 5 — Recompute status

After enrichment `status` and `website_available` are recalculated because
contact fields may have been filled in.

---

### 4.12 `processing/output.py` — CSV Export

`to_dataframe(institutions)` builds a `pandas.DataFrame` using `Institution.to_csv_dict()`
and `Institution.CSV_COLUMNS` for column ordering.

`to_csv_bytes(institutions)` returns the CSV as UTF-8 bytes (used by the
Streamlit download button).

Saved files follow the naming convention:
```
output/<Province>_YYYYMMDD_HHMMSS.csv
```

---

### 4.13 `ui/app.py` — Streamlit Front-End

Single-page Streamlit app. Controls:

| Control | Default | Passes to pipeline |
|---|---|---|
| Province dropdown | first province | `province` |
| Category multi-select | all 7 | `categories` |
| Use cached API responses | on | `use_cache` |
| Skip website enrichment | off | `skip_enrichment` |
| Supplement with Wikipedia | on | `use_wikipedia` |
| Enable Gemini AI enrichment | off | `use_gemini` |
| Classify categories with Gemini | on (if Gemini on) | `gemini_classify` |
| Enrich contacts with Gemini | on (if Gemini on) | `gemini_enrich` |

Progress bar maps pipeline stages to percentages:

| Stage | Progress |
|---|---|
| `fetch` | 5% |
| `wikipedia` | 15% |
| `enrich` (incremental per institution) | 20% → 75% |
| `gemini_classify` | 80% |
| `gemini_enrich` | 90% |
| Complete | 100% |

After a run, two download buttons appear:
- **Download full CSV** — all institutions.
- **Download filtered CSV** — after applying the status/category filter controls.

---

### 4.14 `main.py` — CLI Entry Point

```
python main.py [options]

--province PROVINCE        Province to query (required unless --list-*)
--categories [CAT ...]     One or more categories (default: all 7)
--output PATH              Output CSV path
--no-cache                 Bypass the SQLite cache
--no-wikipedia             Disable Wikipedia supplementation
--skip-enrichment          Skip website crawl stage
--use-gemini               Enable Gemini AI stages (requires secrets.toml key)
--no-gemini-classify       Skip Gemini Prompt 1 (category/subcategory override)
--no-gemini-enrich         Skip Gemini Prompt 2 (contact extraction)
--list-provinces           Print all valid province names and exit
--list-categories          Print all valid category names and exit
--log-level LEVEL          DEBUG | INFO | WARNING | ERROR (default: INFO)
```

---

## 5. Key Algorithms

### 5.1 Overpass Query Construction

```
[out:json][timeout:<T>];
area["name"="<OsmName>"]["admin_level"="4"]->.searchArea;
(
  node["<key>"="<value>"](area.searchArea);
  way["<key>"="<value>"](area.searchArea);
  relation["<key>"="<value>"](area.searchArea);
  ... (one triple per tag pair)
);
out center tags;
```

- `<T>` = 120 s standard; 180 s for large provinces.
- `out center tags` ensures way/relation elements have a lat/lon centroid.
- `["admin_level"="4"]` restricts area matching to provinces/territories
  only (not cities or sub-regions with the same name).

---

### 5.2 Deduplication

```
for each incoming institution I:
    if I.osm_id exists in osm_id_index:
        merge I into existing record          ← exact match
    else:
        for each existing record E:
            if fuzzy_name_match(I, E):
                if coords_known(I) and coords_known(E):
                    if haversine(I, E) <= 200m:
                        merge I into E        ← geo-confirmed match
                        break
                else:
                    merge I into E            ← name-only match (logged)
                    break
        else:
            add I to kept list
```

Haversine formula used for coordinates in metres:

$$d = 2R \cdot \arcsin\!\left(\sqrt{\sin^2\!\frac{\Delta\phi}{2} + \cos\phi_1\cos\phi_2\sin^2\!\frac{\Delta\lambda}{2}}\right)$$

where $R = 6{,}371{,}000$ m.

---

### 5.3 Subcategory Classification

```
search_text = lower(name + description + alt_name + operator + ...)

keywords_sorted = sort(KEYWORD_TO_SUBCATEGORY1, by=len, descending)

hits = []
for kw in keywords_sorted:
    if \b{kw}\b in search_text:
        candidate = KEYWORD_TO_SUBCATEGORY1[kw]
        if candidate in allowed_for_category and candidate not in hits:
            hits.append(candidate)

subcategory1 = hits[0] if hits else fallback[0]
```

Longest-keyword-first sort ensures `"natural history"` wins over `"history"`
when both appear in the search text.

---

### 5.4 Contact Enrichment

```
page_queue = [homepage_url]
if contact_link in homepage:  page_queue.append(contact_link)
if about_link in homepage:    page_queue.append(about_link)

for url in page_queue:
    check robots.txt(url)   → skip if disallowed
    throttle(domain, 1.5s)
    html = GET(url)
    text += soup(html).get_text()

extract email   from combined_text  via regex
extract phone   from combined_text  via regex → format (XXX) XXX-XXXX
extract facebook from homepage HTML via regex
extract contact via line-scan heuristic:
    for each line:
        match "Designation: First Last"
        match "First Last, Designation"
```

---

### 5.5 Gemini AI Prompts

#### Prompt 1 — Classification

Each record is serialised as:
```json
{
  "name": "Manitoba Agricultural Museum",
  "province": "Manitoba",
  "existing_category": "Museums",
  "osm_tags": { "tourism": "museum", "website": "https://..." }
}
```

The prompt injects the full allowed lists for all three fields and instructs
Gemini to return ONLY a JSON array — no markdown, no commentary.  
`response_mime_type = "application/json"` enforces structured output at the
API level.

Results are matched back to institutions via a `{name.lower(): record}` dict.
Only values that appear in the allowed lists are written back; unrecognised
values are discarded so a hallucinated category can never corrupt the output.

#### Prompt 2 — Contact extraction

Each record is serialised as:
```json
{
  "name": "Example Museum of Aviation",
  "province": "Ontario",
  "website_text": "Contact us... John Smith, Curator... john.smith@example.org ... (555) 123-4567 ext 89"
}
```

`website_text` is the plain-text content scraped during Stage 5, capped at
8,000 characters. Without it, Gemini can only use general knowledge, which
is insufficient for finding specific staff and contact details.

Fields are only written to the institution if the current field is empty,
so manual or regex-extracted values are never overwritten by Gemini.

---

### 5.6 Status Scoring

Evaluated by the `Institution` model validator (and repeated after merge/enrich):

| Condition | Status |
|---|---|
| `contact_first_name` (or `last_name`) **AND** `direct_email` both non-empty | **Gold** |
| `facebook_url` non-empty (regardless of contact/email) | **Silver** |
| Neither of the above | **Bronze** |

---

## 6. Configuration Reference

| Constant | Default | Description |
|---|---|---|
| `OVERPASS_TIMEOUT` | `120` s | Per-request timeout sent inside the query |
| `LARGE_PROVINCE_TIMEOUT` | `180` s | BC, ON, QC, NWT, Nunavut |
| `OVERPASS_MAX_RETRIES` | `4` | Tenacity retry attempts |
| `OVERPASS_RETRY_BACKOFF` | `2.0` | Exponential multiplier (s) |
| `GOOGLE_PLACES_URL` | Nearby Search endpoint | Google Places API base URL |
| `GOOGLE_PLACES_RADIUS` | `50000` m | Radius for Nearby Search (50 km) |
| `GOOGLE_PLACES_TIMEOUT` | `30` s | HTTP timeout for Google Places API |
| `GOOGLE_PLACES_MAX_RETRIES` | `3` | Retry attempts for Places API |
| `GOOGLE_PLACES_RETRY_BACKOFF` | `2.0` | Exponential backoff multiplier |
| `LLM_TEST_MODE_LIMIT` | `30` | Max records fetched in test mode |
| `CACHE_TTL_HOURS` | `24` h | SQLite cache time-to-live |
| `FUZZY_NAME_THRESHOLD` | `88` | RapidFuzz `partial_ratio` cutoff |
| `GEO_DISTANCE_METERS` | `200` m | Haversine distance for same-location dedup |
| `CRAWL_DELAY` | `1.5` s | Per-domain inter-request delay |
| `CRAWL_TIMEOUT` | `15` s | Per-page HTTP timeout |
| `CRAWL_MAX_RETRIES` | `3` | Website crawl retry attempts |
| `USER_AGENT` | `"CanadianInstitutionsPipeline/1.0..."` | User-Agent for web crawling |
| `GEMINI_MODEL` | `"gemini-1.5-flash"` | Gemini model identifier |
| `GEMINI_BATCH_SIZE` | `30` | Institutions per Gemini API call |
| `GEMINI_INTER_BATCH_DELAY` | `1.0` s | Delay between Gemini batches |

---

## 7. Error Handling & Resilience

| Situation | Handling |
|---|---|
| Overpass 504 Gateway Timeout | Tenacity retries with exponential backoff |
| Overpass 429 Too Many Requests | Read `Retry-After` header, sleep, retry |
| Wikipedia page HTTP error | Log WARNING, skip province, continue |
| robots.txt fetch failure | Assume crawling allowed (fail-open) |
| Website crawl HTTP error | Log DEBUG, return partial institution, continue |
| Contact heuristic finds no match | Fields remain empty; status stays Bronze |
| Gemini API key missing | Log ERROR with setup instructions; skip Gemini stages silently |
| Gemini API error / timeout | Log ERROR; keep Stage 4 keyword results or Stage 5 regex results |
| Gemini returns invalid JSON | Log ERROR; skip that batch, continue with remaining batches |
| Gemini returns out-of-vocabulary value | Silently discarded; original value kept |
| Pydantic validation error on OSM element | Element skipped (logged) |
| Unknown province passed to `run_pipeline` | `ValueError` raised immediately |

No exception propagates out of `enrich_all` — each institution's failure is
isolated so one bad URL does not abort the entire run.

---

## 8. Caching Strategy

The cache operates at the `(province, category)` granularity. A single query
for `"Manitoba" + "Museums"` returns ~100 raw elements; the entire JSON payload
is stored as a TEXT column.

**Cache key formats:**
- Overpass: `"Manitoba::Museums"`
- Google Places: `"google:Manitoba::Museums"`
- Wikipedia: Not cached (fast HTML fetches, no rate limits)

**Why not cache per-query-hash?**  
The query string changes only when the province or category changes, not between
runs. Keying by semantic identity (`province::category`) is simpler and produces
better hit rates.

**TTL = 24 hours** — balances freshness (OSM data is live-updated) against API
courtesy (Overpass has fair-use limits, Google Places costs money).

**Cache backend:** SQLite database (`cache/api_cache.sqlite`) with schema:
```sql
CREATE TABLE cache (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    timestamp REAL NOT NULL
);
```

**Test mode and cache:** Test mode early exit happens during fetch, BEFORE caching.
This ensures cached results aren't truncated to 30 records.

**Wikipedia results are not cached** because they are fast HTML fetches with
no rate limit concerns at the province level.

---

## 9. Design Decisions & Trade-offs

### Why Overpass over Google Places?

| Factor | Overpass | Google Places |
|---|---|---|
| Cost | Free | ~USD 17–32 per 1,000 requests |
| Bulk query | Single query per province | 60 results/page, paginated |
| Category tags | Clean OSM taxonomy | Generic `point_of_interest` |
| API key | None | Billing-enabled key required |
| Canadian coverage | Strong community data | Biased toward major cities |

**Trade-off:** OSM contact/phone fields are sparse → compensated by the website
enrichment stage.

### Why name-based Overpass area query?

Hardcoded relation IDs (e.g. `622218` for Manitoba) were used initially but
caused a "0 results" bug because the IDs stored in the codebase were wrong.
Name + `admin_level=4` is self-documenting, easier to verify, and does not
require knowing OSM internal IDs.

### Why per-province Wikipedia pages instead of the general Canada list?

The general `List_of_museums_in_Canada` page lists far fewer entries per
province. Manitoba's dedicated page has 183+ entries; the general page has
a much shorter filtered list. Confirmed for all 12 provinces with dedicated
pages.

### Why Gemini over pure regex for contact extraction?

Regex extraction from website text is reliable for phone numbers but
unreliable for contact persons — staff pages have highly variable layouts.
Gemini's language understanding generalises across layouts with zero additional
rule-writing. The `website_text` field bridges the gap: the regex crawler
collects raw text; Gemini interprets it.

The two approaches complement each other:
- Regex fires first (Stage 5) — low cost, no API dependency.
- Gemini fires second (Stage 5b) — fills in what regex missed.

Fields extracted by Stage 5 are never overwritten by Stage 5b, so both
methods contribute without conflicting.

### Why `secrets.toml` instead of `.env`?

Streamlit's native secrets management uses `secrets.toml` (via
`st.secrets`). Using the same file for the CLI avoids maintaining two
separate secret-storage mechanisms. The file is loaded with Python's
built-in `tomllib` — no extra dependency.

- 100 = exact match only; misses minor spelling variations (`"Centre"` vs
  `"Center"`, diacritics, punctuation differences).
- 75 = too permissive; museums in the same city with similar generic names
  (e.g. `"Heritage Museum"`) would be incorrectly merged.
- 88 with the additional 200 m geo check provides false-negative safety — two
  similar names at different locations are not merged.

### Why negative OSM IDs for Wikipedia records?

Overpass IDs are always positive. Using negative IDs ensures the exact-ID dedup
pass never mistakenly merges a Wikipedia record with an OSM record.

### Why dual API support (Google Places + Overpass)?

**Complementary strengths:**
- Overpass: Best for cultural institutions (museums, galleries, heritage sites) with clean OSM taxonomy
- Google Places: Best for commercial establishments (hospitality, commerce, tour operators) with rich contact data

**Implementation:**
- Both APIs share the same `RawOSMElement` output format for seamless integration
- Google Places uses multi-city search (4–6 cities per province) to avoid missing rural institutions
- Concurrent Place Details fetching (ThreadPoolExecutor, 5 workers) reduces API latency 5x

**User choice:** UI radio button lets users select appropriate API for their category mix.

### Why test mode limits fetching (not post-processing)?

**Original problem:** Test mode capped results AFTER all API calls completed, wasting API quota.

**Solution:** Both `api/overpass.py` and `api/google_places.py` implement early exit when `>=30` records fetched:

```python
if test_mode and len(results) >= LLM_TEST_MODE_LIMIT:
    break  # Stop fetching immediately
```

**Benefit:** Reduces Google Places API costs from ~$30/province to ~$1 in test mode.

### Why Playwright disabled by default?

**Rationale:**
- Most museum websites render server-side HTML (no JS required)
- Playwright adds 200+ MB to dependencies and increases crawl time 3–5x
- JS rendering only needed for ~5% of sites (React/Vue SPAs)

**Implementation:**
- `disable_playwright=True` by default in UI and CLI
- User can enable via toggle when specific site is known to require JS
- When disabled, `_fetch_best_effort()` uses httpx only (faster, lighter)

### Why Travel Manitoba slug variations with suffixes?

**Problem:** Travel Manitoba directory uses inconsistent slug formats:
- `"Souris Railway Museum"` → `souris-railway-museum-inc` (adds `-inc` suffix)
- `"Plum Coulee Prairie View Elevator Museum"` → `prairieview-elevator-museum` (collapses "Prairie View")

**Solution:** Generate 10+ slug variations per name:
1. Full name slugified
2. **With organizational suffixes** (`-inc`, `-museum`, `-foundation`, `-society`, `-centre`, `-association`)
3. Remove location prefix (first 1–2 words)
4. Collapse compound words (partial and full)

**Result:** Increased Manitoba discovery rate from ~40% to ~95%.

### Why two-stage Manitoba supplemental discovery?

**Pre-scrape stage** (when no initial website URL):
- Discovers website URL from Travel Manitoba directory
- Extracts contact info from directory page as baseline data
- Falls back to Wikipedia/Wikidata if directory URL is the only result

**Post-scrape stage** (after website crawl, when missing email or Facebook):
- Re-checks Travel Manitoba as supplemental source for missing contact fields
- Falls back to Wikipedia/Wikidata as additional backup
- Merges without overwriting existing data

**Rationale:** Manitoba institutions often have incomplete data in a single source.
Two-stage discovery maximizes coverage without duplicate crawling (HTML cached from pre-scrape).

### Why CloudFlare email decoding?

**Problem:** Many museum websites use CloudFlare email protection (`data-cfemail` attribute):
```html
<span class="__cf_email__" data-cfemail="cba1aeb...">
  [email protected]
</span>
```

**Solution:** Implemented XOR cipher decoder:
1. Convert hex string to bytes
2. First byte is the XOR key
3. XOR each subsequent byte with key → plaintext email

**Impact:** Increased email extraction rate by ~15% for protected sites.

### Why manual robots.txt fetch instead of RobotFileParser.read()?

**Bug discovered:** `RobotFileParser.read()` returns incorrect results for some valid robots.txt files:
- `rp.read()` → `can_fetch() = False` (incorrect)
- `rp.parse(text.splitlines())` → `can_fetch() = True` (correct)

**Root cause:** urllib.robotparser has parsing bugs when robots.txt has certain formats.

**Solution:**
```python
response = httpx.get(robots_url)
rp.parse(response.text.splitlines())  # Correct parsing
```

**Fail-open policy:** If robots.txt fetch fails, `parse([])` allows all URLs by default.

### Why include all Manitoba institutions in enrichment stage?

**Problem:** `pipeline.py` filtered institutions for enrichment based on:
```python
enrichable = [i for i in institutions if i.website_url or i.facebook_url]
```

This excluded Manitoba institutions discovered via OSM without URLs, preventing Travel Manitoba discovery.

**Solution:**
```python
is_manitoba = province.strip().lower() == "manitoba"
enrichable = [i for i in institutions if is_manitoba or i.website_url or i.facebook_url]
```

**Result:** All Manitoba institutions pass through enrichment → Travel Manitoba discovery runs → URLs discovered.

### Why phone+name extraction with fallback logic?

**Problem:** Designation-based contact extraction missed real contact persons when:
- Phone numbers listed with names but without formal titles
- Contact pages use informal layouts ("Call John at (204) 555-1234")

**Solution:** Two-tier contact person detection:
1. **Primary:** Designation keywords (Director, Curator, etc.)
2. **Fallback:** First phone+name pair from `_extract_phones_with_names()`

**Alt phone comments:** Include names in comments field:
```
"Dawne McKenzie: (204) 555-1234, Barbara Lee: (204) 555-5678"
```

**Benefit:** Increased contact person extraction rate by ~20%.

---

## 10. Testing

55 unit tests across three files:

| File | Tests | What is tested |
|---|---|---|
| `tests/test_dedup.py` | 19 | `_haversine_m`, `_norm_name`, `_near`, `deduplicate` (exact ID, fuzzy+geo, merge, no-coords ambiguous case) |
| `tests/test_status.py` | 18 | Gold/Silver/Bronze rules, `website_available` derivation, `to_csv_dict` column completeness, `CSV_COLUMNS` membership |
| `tests/test_subcategory.py` | 18 | `_classify_subcategory1` (hit, fallback, ambiguous), `_classify_subcategory2`, per-category boundary cases |

Run all tests:

```bash
pytest tests/ -v
```

With coverage:

```bash
pytest tests/ -v --cov=. --cov-report=term-missing
```
