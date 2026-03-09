# Canadian Institutions Pipeline

A Python 3.11+ application that discovers, enriches, and exports Canadian cultural
institutions (museums, art galleries, zoos, aquariums, botanical gardens, archives,
heritage sites, hospitality, commerce, and tour operators) as a structured CSV.

Data is sourced from **OpenStreetMap (Overpass API)** or **Google Places API** and
optionally enriched with **Google Gemini AI** for improved subcategory classification
and contact extraction.

---

## Data Source Options

The pipeline supports two API sources that you can select in the UI:

### OpenStreetMap / Overpass (Default)

**Recommended for cultural institutions (museums, galleries, heritage sites).**

| Factor | Overpass (OSM) | Google Places |
|---|---|---|
| Cost | **Free, no billing** | US $17–32 per 1 000 requests |
| API key | **None required** | Billing-enabled key required |
| Bulk queries | **Single query per province** | Multiple paginated requests |
| Category tags | Clean `tourism`, `historic`, `amenity` tags | Generic types |
| Canadian coverage | Excellent for cultural sites | Better for hospitality/commerce |
| Contact data | Often sparse | **Rich contact information** |

**Trade-off:** OSM contact/phone fields are often sparse, but the enrichment stage
compensates by crawling each institution's official website.

### Google Places API

**Recommended for Hospitality, Commerce, and Tour Operators categories.**

Google Places provides richer contact information (phone, website, address) but:
- Requires an API key with billing enabled
- Has usage costs (~$200/month free tier included)
- Better suited for commercial establishments than cultural institutions
- Uses multi-city search strategy (4+ cities per province) for comprehensive coverage
- Fetches detailed information via concurrent Place Details API calls
- Supports test mode (limits to 30 records during fetch phase)

---

## Project Structure

```
pipeline/
├── main.py                  # Dual-mode entry point (CLI + Streamlit)
├── pipeline.py              # Orchestrator (fetch → convert → dedup → classify → enrich → Gemini)
├── config.py                # All constants (OSM names, thresholds, keywords, Gemini settings)
├── models.py                # Pydantic data models
├── secrets.toml             # API keys (Gemini) — DO NOT commit to version control
├── requirements.txt
├── README.md
│
├── api/
│   ├── __init__.py
│   ├── overpass.py          # Overpass API client (retry, rate-limit)
│   ├── google_places.py     # Google Places API client (alternative to Overpass)
│   ├── wikipedia.py         # Wikipedia per-province museum list scraper
│   ├── gemini.py            # Google Gemini AI enrichment (classification + contacts)
│   ├── openai_llm.py        # OpenAI GPT enrichment (alternative to Gemini)
│   └── cache.py             # SQLite-backed response cache (24 h TTL)
│
├── processing/
│   ├── __init__.py
│   ├── converter.py         # RawOSMElement → Institution (phone & URL normalisation)
│   ├── dedup.py             # Fuzzy name + geo deduplication
│   ├── subcategory.py       # Keyword-based subcategory classification
│   ├── enrichment.py        # Website crawl (robots.txt, rate-limit, extraction)
│   └── output.py            # pandas DataFrame + CSV bytes helpers
│
├── ui/
│   ├── __init__.py
│   └── app.py               # Streamlit front-end
│
├── tests/
│   ├── __init__.py
│   ├── test_dedup.py
│   ├── test_subcategory.py
│   └── test_status.py
│
├── .streamlit/
│   └── config.toml          # Streamlit theme (blue primary colour)
│
├── cache/                   # Auto-created – SQLite cache files
└── output/                  # Auto-created – CSV output files
```

---

## Setup

### 1. Prerequisites

- Python 3.11 or later
- `pip` (or `pip3`)

### 2. Create a virtual environment

```bash
# Windows
python -m venv .venv
.venv\Scripts\activate

# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure API keys (optional)

#### For Google Places API (if using Google Places as data source)

Create or edit `secrets.toml` in the project root:

```toml
[google_places]
api_key = "YOUR_GOOGLE_PLACES_API_KEY_HERE"
```

**How to get a Google Places API key:**
1. Go to [Google Cloud Console](https://console.cloud.google.com/apis/credentials)
2. Create a project or select an existing one
3. Enable the "Places API" for your project
4. Create credentials → API Key
5. Copy the key to `secrets.toml`

**Note:** Google Places API requires billing enabled but includes $200/month free credit.

#### For Gemini AI (optional — for enhanced classification and contact extraction)

Add your free Gemini API key to `secrets.toml`:

```toml
gemini_api_key = "YOUR_GEMINI_API_KEY_HERE"
```

Get a free key at [aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey).  

#### For OpenAI GPT (alternative to Gemini)

```toml
openai_api_key = "YOUR_OPENAI_API_KEY_HERE"
```

> **Security:** `secrets.toml` is listed in `.gitignore` and should never be committed.
>
> **The pipeline works fully without API keys** — OpenStreetMap/Overpass requires no key,
> and AI enrichment is opt-in.

---

## Usage

### Streamlit UI

```bash
streamlit run ui/app.py
```

Open [http://localhost:8501](http://localhost:8501) in your browser.

- Choose a **province** from the dropdown.
- Select one or more **categories** (defaults to all 10 categories).
- Choose **Data Source**: OpenStreetMap (Overpass) or Google Places API.
- Toggle **cache**, **enrichment**, **Wikipedia**, and **Gemini AI** options.
- Toggle **Use detailed website_text** to control LLM context depth (default is minimal: institution name + province only).
- Toggle **Test Mode** to limit API calls to 30 records (useful for cost-effective testing).
- Toggle **JavaScript Rendering** (Playwright) — disabled by default, enable only for sites requiring JS.
- Click **▶ Run Pipeline**.
- Download full or filtered CSV with the download buttons.

**Categories available:**
- Museums
- Art Galleries
- Zoos
- Aquariums
- Botanical Gardens
- Archives
- Heritage Sites
- **Hospitality** (hotels, hostels, lodging)
- **Commerce** (restaurants, cafes, shopping, government offices)
- **Tour Operators** (travel agencies, tour services)

### CLI

```bash
# Basic usage
python main.py --province Ontario

# Specific categories
python main.py --province "British Columbia" --categories Museums "Art Galleries"

# Disable cache, skip enrichment, custom output path
python main.py --province Quebec --no-cache --skip-enrichment --output ~/results/qc.csv

# Use Google Places API instead of Overpass (requires API key)
python main.py --province Ontario --use-google-places

# Enable Gemini AI enrichment (requires key in secrets.toml)
python main.py --province Manitoba --categories Museums --use-gemini

# Gemini classification only (skip contact enrichment)
python main.py --province Ontario --use-gemini --no-gemini-enrich

# Gemini contact enrichment only (skip classification)
python main.py --province Ontario --use-gemini --no-gemini-classify

# Skip Wikipedia supplementation
python main.py --province Ontario --no-wikipedia

# Skip additional URL enrichment scans (faster Manitoba runs)
python main.py --province Manitoba --skip-additional-url-enrichment

# Disable JavaScript rendering (faster, no Playwright)
python main.py --province Manitoba --disable-playwright

# Use minimal website_text for LLM (institution name + province only)
python main.py --province Ontario --use-gemini --minimal-website-text

# Use detailed scraped website_text for LLM
python main.py --province Ontario --use-gemini --detailed-website-text

# List all provinces
python main.py --list-provinces

# List all categories
python main.py --list-categories

# Verbose logging
python main.py --province Ontario --log-level DEBUG

# Fast Manitoba (OSM + cache + Wikipedia, no LLM, no test mode, no Playwright,
# and skip additional Manitoba URL enrichment probes)
python main.py --province Manitoba --categories Museums "Art Galleries" Zoos Aquariums "Botanical Gardens" Archives "Heritage Sites" --disable-playwright --skip-additional-url-enrichment
```

### CLI flags reference

| Flag | Description |
|---|---|
| `--province` | Province / territory to query (required) |
| `--categories` | One or more category names (default: all 10 categories) |
| `--output` | Output CSV path (default: `output/<province>_<timestamp>.csv`) |
| `--use-google-places` | Use Google Places API instead of Overpass (requires API key) |
| `--test-mode` | Limit API calls to 30 records (for cost-effective testing) |
| `--no-cache` | Bypass the SQLite cache |
| `--no-wikipedia` | Skip Wikipedia museum supplementation |
| `--skip-enrichment` | Skip website crawling stage |
| `--skip-additional-url-enrichment` | Skip additional URL enrichment scans during Manitoba enrichment (alias: `--skip-manitoba-travel-scan`) |
| `--disable-playwright` | Disable JavaScript rendering (Playwright) — on by default |
| `--use-gemini` | Enable Gemini AI stages (requires `secrets.toml` key) |
| `--minimal-website-text` | Send only institution name + province to LLM (default mode) |
| `--detailed-website-text` | Send detailed scraped website_text to LLM |
| `--no-gemini-classify` | Skip Gemini Prompt 1 (category/subcategory override) |
| `--no-gemini-enrich` | Skip Gemini Prompt 2 (contact extraction) |
| `--list-provinces` | Print valid province names and exit |
| `--list-categories` | Print valid category names and exit |
| `--log-level` | `DEBUG` / `INFO` / `WARNING` / `ERROR` (default: `INFO`) |

---

## CSV Output Columns

| Column | Description |
|---|---|
| `Museum name` | Institution name |
| `category` | Primary OSM category |
| `subcategory1` | Thematic subcategory (keyword-mapped) |
| `subcategory2` | Operational type (Public / Non-profit / etc.) |
| `Contact person first name` | Extracted from website |
| `Contact person last name` | Extracted from website |
| `Designation` | Role title (Director, Curator, etc.) |
| `direct Email ID` | Direct email from website |
| `Phone Number` | Formatted (XXX) XXX-XXXX |
| `extension(phone)` | Separated extension |
| `Latitude` | WGS-84 latitude |
| `Longitude` | WGS-84 longitude |
| `full url of Website with http` | Normalised URL |
| `facebook_url` | Facebook page URL |
| `website_available` | Yes / No |
| `status` | Gold / Silver / Bronze |

### Status Rules

| Status | Criteria |
|---|---|
| **Gold** | Contact person **AND** direct email available |
| **Silver** | No contact/email but Facebook page available |
| **Bronze** | No contact info and no Facebook page |

---

## Caching

API responses are cached in `cache/api_cache.sqlite` with a 24-hour TTL.

- Hit: reuse cached response
- Miss / Expired: fetch from Overpass, store result

Use `--no-cache` / toggle in UI to bypass.

Manitoba supplemental URL discovery (Travel Manitoba lookups, including misses/404 outcomes)
is also cached, so repeated Manitoba runs avoid re-probing the same failed URLs.

---

## Enrichment

### Stage 1 — Website crawl (always available)

For each institution with a website URL:

1. **robots.txt compliance** – Uses manual fetch + parse() to avoid urllib bugs; allows crawling when robots.txt is unavailable.
2. Fetches homepage → contact page → about/team page (max 3 pages per domain).
3. **Extracts:**
   - **Email addresses** — including CloudFlare-protected emails (data-cfemail XOR decoding)
   - **Phone numbers** — with extensions (regex, normalised to `(XXX) XXX-XXXX` format)
   - **Phone+name pairs** — extracts contact names associated with phone numbers
   - **Contact person** — name & designation (heuristic patterns + fallback to first phone+name pair)
   - **Facebook URL** — link scan from homepage and embedded pages
4. Applies a **1.5-second delay** between requests to the same domain.
5. Stores the full page text (up to 8 000 chars) in `_website_text` for use by Gemini.

### Stage 1b — Manitoba Travel Manitoba Discovery (Manitoba only)

**Two-stage supplemental discovery for Manitoba institutions:**

Can be disabled with `--skip-additional-url-enrichment` (CLI, alias: `--skip-manitoba-travel-scan`) or **Skip Additional URL Enrichment** (UI).

**Pre-scrape discovery** (when institution has no website URL):
- Tries Travel Manitoba directory with multiple slug variations:
  - Full name slugified
  - Remove location prefix (first 1-2 words)
  - Collapse compound words ("Prairie View" → "prairieview")
  - Add organizational suffixes (-inc, -museum, -foundation, etc.)
- Extracts website, email, phone, Facebook from Travel Manitoba page
- Falls back to Wikipedia/Wikidata if Travel Manitoba returns only directory page

**Performance optimization:** Before slug probing, the pipeline first crawls the paginated
Travel Manitoba museums listing and builds an index of valid `/directory/...` links.
If a museum slug is not in that index, it skips brute-force slug probing to avoid repeated 404s.

**Post-scrape discovery** (when missing email or Facebook after website crawl):
- Re-checks Travel Manitoba for supplemental contact information
- Falls back to Wikipedia/Wikidata as additional source
- Merges discovered data without overwriting existing fields

### Stage 2 — Gemini AI (optional, requires API key)

Two independent Gemini prompts run after the website crawl:

#### Prompt 1 — Category & subcategory classification

Sends batches of 30 institutions to Gemini with the institution name, province,
and OSM tags. Gemini assigns:
- `category` from a fixed list of 7
- `subcategory1` from an expanded list of 15 thematic types
- `subcategory2` from a detailed list of 80+ specialisations

This replaces the keyword-based classifier with semantically accurate assignments.

#### Prompt 2 — Contact extraction

Sends batches of 30 institutions to Gemini with the crawled `website_text`.
Gemini extracts:
- Contact person (first name, last name, designation)
- Direct email, phone, extension
- Coordinates and website URL (if not already known)

This significantly increases the Gold record rate compared to regex-only extraction.

**Tip:** For the best results, enable both website enrichment **and** Gemini enrichment —
the crawl provides the `website_text` that Gemini reads to find contacts.

---

## Running Tests

```bash
# All tests
pytest tests/ -v

# With coverage report
pytest tests/ -v --cov=. --cov-report=term-missing

# Individual test file
pytest tests/test_dedup.py -v
pytest tests/test_subcategory.py -v
pytest tests/test_status.py -v
```

---

## Incomplete Output on Failures (CLI)

If the CLI run is interrupted (`Ctrl+C`) or fails with an exception, the pipeline now attempts to save
partial results to:

`<output-stem>-incomplete.csv`

in the same output folder.

---

## Assumptions

1. **OSM data completeness:** Heritage Sites are searched using `historic=*` and `heritage=*`
   tags. Sites without any historic tag in OSM will not appear.

2. **Enrichment accuracy:** Contact-person extraction is heuristic; it works well on
   structured staff pages but may miss unusual layouts.

3. **robots.txt compliance:** The crawler respects `robots.txt` using manual fetch + parse()
   to avoid urllib.robotparser bugs. If robots.txt cannot be fetched, all URLs are allowed
   by default (fail-open policy).

4. **Botanical Gardens filter:** Requires BOTH `leisure=garden` AND `garden:type=botanical`
   in OSM to avoid returning every park. This may miss unlabelled botanical gardens.

5. **Rate limits:** Overpass `overpass-api.de` allows approximately 2 simultaneous
   connections and 10 000 requests/day. The pipeline queries one category at a time with
   a 1-second inter-request delay; this is well within fair-use limits.

6. **Gemini accuracy:** Gemini's contact extraction depends entirely on the quality of
   the crawled `website_text`. Institutions whose websites block crawlers, use JavaScript
   rendering, or have no staff page will still return Bronze status.

7. **Gemini rate limits:** The free Gemini tier allows 15 requests/minute. The pipeline
   uses a 1-second inter-batch delay; for provinces with many institutions (Ontario 500+),
   consider using `--no-gemini-enrich` and running classification only.

---

## License

Data sourced from OpenStreetMap is subject to the
[Open Database Licence (ODbL)](https://opendatacommons.org/licenses/odbl/).
