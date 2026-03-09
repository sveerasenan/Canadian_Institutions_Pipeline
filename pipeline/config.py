"""
config.py – Central configuration for the Canadian Institutions Pipeline.
"""
from __future__ import annotations

from pathlib import Path

# ── Project root ──────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent

# ── Cache ─────────────────────────────────────────────────────────────────────
CACHE_DB = BASE_DIR / "cache" / "api_cache.sqlite"
CACHE_TTL_HOURS = 24  # Hours before a cached Overpass response expires

# ── Output ────────────────────────────────────────────────────────────────────
OUTPUT_DIR = BASE_DIR / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

# ── Overpass API ──────────────────────────────────────────────────────────────
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OVERPASS_TIMEOUT = 120          # seconds per request
OVERPASS_MAX_RETRIES = 4
OVERPASS_RETRY_BACKOFF = 2.0    # seconds (exponential)

# ── Google Places API ─────────────────────────────────────────────────────────
GOOGLE_PLACES_URL = "https://maps.googleapis.com/maps/api/place"
GOOGLE_PLACES_TIMEOUT = 30      # seconds per request
GOOGLE_PLACES_MAX_RETRIES = 3
GOOGLE_PLACES_RETRY_BACKOFF = 2.0
GOOGLE_PLACES_RADIUS = 50000    # 50km radius for place searches

# ── Web Crawl ─────────────────────────────────────────────────────────────────
CRAWL_DELAY = 1.5               # seconds between requests per domain
CRAWL_TIMEOUT = 15
CRAWL_MAX_RETRIES = 3
CRAWL_MAX_WORKERS = 4           # bounded parallel enrichment workers
USER_AGENT = (
    "CanadianInstitutionsPipeline/1.0 "
    "(educational data project; contact: pipeline@example.com)"
)

# ── Fuzzy dedup thresholds ────────────────────────────────────────────────────
FUZZY_NAME_THRESHOLD = 88       # RapidFuzz partial_ratio score (0-100)
GEO_DISTANCE_METERS = 200       # Maximum distance (m) for same-location dedup

# ── Canadian provinces / territories ─────────────────────────────────────────
# OSM admin_level=4 boundary names used in Overpass name-based area queries.
# Using name-based lookup (area["name"="..."]["admin_level"="4"]) is more
# reliable than hardcoded relation IDs, which can become stale.
#
# Large provinces (BC, Ontario, Quebec, NWT, Nunavut) use a longer timeout
# to avoid 504 Gateway Timeouts from Overpass.
PROVINCE_OSM_NAMES: dict[str, str] = {
    "Alberta":                        "Alberta",
    "British Columbia":               "British Columbia",
    "Manitoba":                       "Manitoba",
    "New Brunswick":                  "New Brunswick",
    "Newfoundland and Labrador":      "Newfoundland and Labrador",
    "Northwest Territories":          "Northwest Territories",
    "Nova Scotia":                    "Nova Scotia",
    "Nunavut":                        "Nunavut",
    "Ontario":                        "Ontario",
    "Prince Edward Island":           "Prince Edward Island",
    "Quebec":                         "Québec",   # OSM uses accented form
    "Saskatchewan":                   "Saskatchewan",
    "Yukon":                          "Yukon",
}

# Provinces that need a longer Overpass timeout due to large geographic size
LARGE_PROVINCE_TIMEOUT: dict[str, int] = {
    "British Columbia":           180,
    "Ontario":                    180,
    "Quebec":                     180,
    "Northwest Territories":      180,
    "Nunavut":                    180,
}

# ── Wikipedia per-province museum list pages ──────────────────────────────────
# Dedicated pages exist for all provinces except Nunavut (falls back to the
# general Canada page filtered by province section).
WIKIPEDIA_PROVINCE_PAGES: dict[str, str] = {
    "Alberta":                    "https://en.wikipedia.org/wiki/List_of_museums_in_Alberta",
    "British Columbia":           "https://en.wikipedia.org/wiki/List_of_museums_in_British_Columbia",
    "Manitoba":                   "https://en.wikipedia.org/wiki/List_of_museums_in_Manitoba",
    "New Brunswick":              "https://en.wikipedia.org/wiki/List_of_museums_in_New_Brunswick",
    "Newfoundland and Labrador":  "https://en.wikipedia.org/wiki/List_of_museums_in_Newfoundland_and_Labrador",
    "Northwest Territories":      "https://en.wikipedia.org/wiki/List_of_museums_in_the_Northwest_Territories",
    "Nova Scotia":                "https://en.wikipedia.org/wiki/List_of_museums_in_Nova_Scotia",
    "Nunavut":                    None,   # no dedicated page; uses general Canada page
    "Ontario":                    "https://en.wikipedia.org/wiki/List_of_museums_in_Ontario",
    "Prince Edward Island":       "https://en.wikipedia.org/wiki/List_of_museums_in_Prince_Edward_Island",
    "Quebec":                     "https://en.wikipedia.org/wiki/List_of_museums_in_Quebec",
    "Saskatchewan":               "https://en.wikipedia.org/wiki/List_of_museums_in_Saskatchewan",
    "Yukon":                      "https://en.wikipedia.org/wiki/List_of_museums_in_Yukon",
}

# Fallback for provinces without a dedicated page
WIKIPEDIA_MUSEUMS_URL = "https://en.wikipedia.org/wiki/List_of_museums_in_Canada"
WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"

PROVINCES = list(PROVINCE_OSM_NAMES.keys())

# ── Category → OSM tag mappings ───────────────────────────────────────────────
# Each category maps to one or more (key, value) tag pairs.
CATEGORY_OSM_TAGS: dict[str, list[tuple[str, str]]] = {
    "Museums":           [("tourism", "museum")],
    "Art Galleries":     [("tourism", "gallery"), ("art", "gallery")],
    "Zoos":              [("tourism", "zoo")],
    "Aquariums":         [("tourism", "aquarium")],
    "Botanical Gardens": [("leisure", "garden"), ("garden:type", "botanical")],
    "Archives":          [("amenity", "archive"), ("historic", "archive")],
    "Heritage Sites":    [
        ("historic", "monument"),
        ("historic", "memorial"),
        ("historic", "archaeological_site"),
        ("historic", "building"),
        ("historic", "ruins"),
        ("heritage", "yes"),
        ("heritage:operator", "*"),
    ],
    "Hospitality":       [("tourism", "hotel"), ("tourism", "hostel")],
    "Commerce":          [("amenity", "townhall"), ("office", "government")],
    "Tour Operators":    [("office", "travel_agent")],
}

# ── Category → Google Places API type mappings ────────────────────────────────
# Each category maps to Google Places API types and optional keywords
CATEGORY_GOOGLE_PLACES: dict[str, dict] = {
    "Museums": {
        "types": ["museum"],
        "keywords": []
    },
    "Art Galleries": {
        "types": ["art_gallery"],
        "keywords": []
    },
    "Zoos": {
        "types": ["zoo"],
        "keywords": []
    },
    "Aquariums": {
        "types": ["aquarium"],
        "keywords": []
    },
    "Botanical Gardens": {
        "types": ["tourist_attraction"],
        "keywords": ["botanical garden"]
    },
    "Archives": {
        "types": ["library"],
        "keywords": ["archive"]
    },
    "Heritage Sites": {
        "types": ["historical_landmark"],
        "keywords": []
    },
    "Hospitality": {
        "types": ["lodging"],
        "keywords": []
    },
    "Commerce": {
        "types": ["restaurant", "cafe", "shopping_mall"],
        "keywords": []
    },
    "Tour Operators": {
        "types": ["travel_agency"],
        "keywords": []
    },
}

CATEGORIES = list(CATEGORY_OSM_TAGS.keys())

# ── Subcategory vocabularies ──────────────────────────────────────────────────
# Subcategory1 values are drawn from a shared vocabulary and mapped to the
# categories where they are most applicable.
SUBCATEGORY1_BY_CATEGORY: dict[str, list[str]] = {
    "Museums": [
        "Art Museums",
        "History Museums",
        "Science & Technology",
        "Natural History",
        "Ethnography & Anthropology",
        "Children's Museums",
        "Specialized Museums",
        "Memorial & Historical Sites",
        "Science Centres",
        "Indigenous & Cultural Centres",
        "Architecture Museums",
        "Outdoor Museums & Heritage Parks",
        "Contemporary and Digital Museums",
    ],
    "Art Galleries": [
        "Art Museums",
        "Contemporary and Digital Museums",
        "Indigenous & Cultural Centres",
        "Specialized Museums",
    ],
    "Zoos": [
        "Zoos & Aquariums",
        "Specialized Museums",
    ],
    "Aquariums": [
        "Zoos & Aquariums",
        "Specialized Museums",
    ],
    "Botanical Gardens": [
        "Botanical Gardens",
        "Outdoor Museums & Heritage Parks",
        "Specialized Museums",
    ],
    "Archives": [
        "History Museums",
        "Ethnography & Anthropology",
        "Indigenous & Cultural Centres",
        "Specialized Museums",
    ],
    "Heritage Sites": [
        "Memorial & Historical Sites",
        "Outdoor Museums & Heritage Parks",
        "Indigenous & Cultural Centres",
        "Architecture Museums",
        "History Museums",
    ],
    "Hospitality": [
        "Hotels & Accommodations",
        "Hostels & Budget Lodging",
        "Specialized Lodging",
    ],
    "Commerce": [
        "Dining & Food Services",
        "Retail & Shopping",
        "Government & Civic",
    ],
    "Tour Operators": [
        "Travel Agencies",
        "Tour Services",
        "Specialized Tours",
    ],
}

SUBCATEGORY2_OPTIONS: list[str] = [
    # Fine Arts & Visual
    "Fine Arts",
    "Contemporary Art",
    "Modern Art",
    "Classical Art",
    "Sculpture",
    "Painting",
    "Photography",
    "Crafts and Decorative Arts",
    # History
    "National History",
    "Regional/Local History",
    "Cultural History",
    "Social History",
    "Military History",
    "Biographical",
    # Science
    "Natural Sciences",
    "Physical Sciences",
    "Life Sciences",
    "Engineering",
    "Innovation and Invention",
    "Space Exploration",
    "Technology Exhibits",
    # Natural History
    "Zoology",
    "Botany",
    "Geology",
    "Paleontology",
    "Ecology",
    "Environmental Studies",
    # Ethnography & Culture
    "Cultural Anthropology",
    "Archaeology",
    "Indigenous Cultures",
    "Folk Art and Traditions",
    "Ethnographic Collections",
    # Interactive & Educational
    "Interactive Exhibits",
    "Educational Experiences",
    "Hands-on Learning",
    "Edutainment",
    "Family-Friendly Attractions",
    # Specialized Topics
    "Transportation",
    "Aviation",
    "Maritime",
    "Automotive",
    "Sports",
    "Music",
    "Performing Arts",
    "Fashion and Textiles",
    # Heritage
    "Historic Buildings",
    "Monuments",
    "Battlefields",
    "Heritage Sites",
    "Presidential Libraries",
    # Zoos & Aquariums
    "Zoological Parks",
    "Marine Life Exhibits",
    "Exotic Animal Collections",
    "Conservation and Research",
    # Botanical
    "Themed Gardens",
    "Plant Collections",
    "Greenhouses",
    "Educational Trails",
    # Learning Modalities
    "Hands-on Demonstrations",
    "Experimental Learning",
    "Planetariums",
    # Indigenous-specific
    "First Nations Exhibits",
    "Métis Cultural Displays",
    "Inuit Art and Traditions",
    "Multicultural Celebrations",
    # Architecture
    "Historic Architecture",
    "Modern Architecture",
    "Urban Design",
    "Landscape Architecture",
    "Interior Design",
    "Architectural Models and Drawings",
    # Outdoor & Living History
    "Living History Farms",
    "Pioneer Villages",
    "Open-Air Exhibitions",
    "Reconstructed Historic Sites",
    # Digital & Immersive
    "Virtual Exhibitions",
    "Interactive Installations",
    "Immersive Experiences",
    "Multimedia Displays",
]

# ── Keyword maps for subcategory inference ────────────────────────────────────
# Maps lowercase keywords found in name/description → subcategory1/2 values.
# Keywords are sorted longest-first so more specific phrases match before
# shorter overlapping keywords (e.g. "science centre" before "science").
KEYWORD_TO_SUBCATEGORY1: dict[str, str] = {
    # Science / Technology
    "science centre": "Science Centres",
    "science center": "Science Centres",
    "planetarium": "Science Centres",
    "natural history": "Natural History",
    "natural science": "Natural History",
    "science": "Science & Technology",
    "technology": "Science & Technology",
    "tech": "Science & Technology",
    # Art
    "art museum": "Art Museums",
    "art gallery": "Art Museums",
    "fine art": "Art Museums",
    # History / Heritage
    "living history": "Outdoor Museums & Heritage Parks",
    "heritage park": "Outdoor Museums & Heritage Parks",
    "pioneer village": "Outdoor Museums & Heritage Parks",
    "open-air": "Outdoor Museums & Heritage Parks",
    "outdoor museum": "Outdoor Museums & Heritage Parks",
    "history": "History Museums",
    "historical": "History Museums",
    "heritage": "History Museums",
    "archive": "History Museums",
    # Ethnography & Anthropology
    "ethnograph": "Ethnography & Anthropology",
    "anthropolog": "Ethnography & Anthropology",
    "folk": "Ethnography & Anthropology",
    # Children's
    "children": "Children's Museums",
    "child": "Children's Museums",
    "youth": "Children's Museums",
    "kids": "Children's Museums",
    # Memorial / War
    "battlefield": "Memorial & Historical Sites",
    "memorial": "Memorial & Historical Sites",
    "military": "Memorial & Historical Sites",
    "veteran": "Memorial & Historical Sites",
    "war": "Memorial & Historical Sites",
    "regiment": "Memorial & Historical Sites",
    # Indigenous
    "cultural centre": "Indigenous & Cultural Centres",
    "cultural center": "Indigenous & Cultural Centres",
    "indigenous": "Indigenous & Cultural Centres",
    "first nation": "Indigenous & Cultural Centres",
    "métis": "Indigenous & Cultural Centres",
    "inuit": "Indigenous & Cultural Centres",
    "aboriginal": "Indigenous & Cultural Centres",
    # Architecture
    "architect": "Architecture Museums",
    "fort": "Architecture Museums",
    "castle": "Architecture Museums",
    "château": "Architecture Museums",
    # Contemporary / Digital
    "contemporary": "Contemporary and Digital Museums",
    "digital": "Contemporary and Digital Museums",
    "immersive": "Contemporary and Digital Museums",
    # Zoos & Aquariums
    "wildlife": "Zoos & Aquariums",
    "safari": "Zoos & Aquariums",
    "zoo": "Zoos & Aquariums",
    "aquarium": "Zoos & Aquariums",
    "marine": "Zoos & Aquariums",
    "raptor": "Zoos & Aquariums",
    # Botanical Gardens
    "botanical": "Botanical Gardens",
    "arboretum": "Botanical Gardens",
    "garden": "Botanical Gardens",
    "greenhouse": "Botanical Gardens",
    # Outdoor / Heritage Parks
    "pioneer": "Outdoor Museums & Heritage Parks",
    "outdoor": "Outdoor Museums & Heritage Parks",
    "village": "Outdoor Museums & Heritage Parks",
    # Fallback
    "museum": "Specialized Museums",
}

KEYWORD_TO_SUBCATEGORY2: dict[str, str] = {
    # Fine Arts & Visual
    "contemporary art": "Contemporary Art",
    "modern art": "Modern Art",
    "fine art": "Fine Arts",
    "classical art": "Classical Art",
    "classical": "Classical Art",
    "sculpture": "Sculpture",
    "painting": "Painting",
    "photograph": "Photography",
    "photography": "Photography",
    "photo": "Photography",
    "craft": "Crafts and Decorative Arts",
    "decorative": "Crafts and Decorative Arts",
    # History
    "national history": "National History",
    "regional history": "Regional/Local History",
    "local history": "Regional/Local History",
    "cultural history": "Cultural History",
    "social history": "Social History",
    "military history": "Military History",
    "military": "Military History",
    "war": "Military History",
    "regiment": "Military History",
    "veteran": "Military History",
    "biograph": "Biographical",
    # Science
    "natural science": "Natural Sciences",
    "physical science": "Physical Sciences",
    "life science": "Life Sciences",
    "engineer": "Engineering",
    "innovation": "Innovation and Invention",
    "invention": "Innovation and Invention",
    "space exploration": "Space Exploration",
    "technology exhibit": "Technology Exhibits",
    "planetarium": "Planetariums",
    # Natural History
    "zoolog": "Zoology",
    "botan": "Botany",
    "geolog": "Geology",
    "paleontolog": "Paleontology",
    "fossil": "Paleontology",
    "ecolog": "Ecology",
    "environment": "Environmental Studies",
    # Ethnography & Culture
    "anthropolog": "Cultural Anthropology",
    "archaeolog": "Archaeology",
    "indigenous culture": "Indigenous Cultures",
    "indigenous": "Indigenous Cultures",
    "first nation": "Indigenous Cultures",
    "folk art": "Folk Art and Traditions",
    "tradition": "Folk Art and Traditions",
    "ethnograph": "Ethnographic Collections",
    # Interactive & Educational
    "interactive exhibit": "Interactive Exhibits",
    "educational experience": "Educational Experiences",
    "hands-on learning": "Hands-on Learning",
    "edutainment": "Edutainment",
    "family": "Family-Friendly Attractions",
    # Specialized Topics
    "aviation": "Aviation",
    "maritime": "Maritime",
    "naval": "Maritime",
    "automotive": "Automotive",
    "railway": "Transportation",
    "transport": "Transportation",
    "sport": "Sports",
    "music": "Music",
    "performing art": "Performing Arts",
    "fashion": "Fashion and Textiles",
    "textile": "Fashion and Textiles",
    # Heritage
    "historic building": "Historic Buildings",
    "monument": "Monuments",
    "battlefield": "Battlefields",
    "heritage site": "Heritage Sites",
    # Zoos & Aquariums
    "marine life": "Marine Life Exhibits",
    "aquarium": "Marine Life Exhibits",
    "exotic animal": "Exotic Animal Collections",
    "conservation": "Conservation and Research",
    "zoological park": "Zoological Parks",
    "zoo": "Zoological Parks",
    # Botanical
    "themed garden": "Themed Gardens",
    "plant collection": "Plant Collections",
    "greenhouse": "Greenhouses",
    "educational trail": "Educational Trails",
    # Learning
    "hands-on demonstration": "Hands-on Demonstrations",
    "experimental": "Experimental Learning",
    # Indigenous-specific
    "métis": "Métis Cultural Displays",
    "inuit": "Inuit Art and Traditions",
    "multicultural": "Multicultural Celebrations",
    # Architecture
    "historic architect": "Historic Architecture",
    "modern architect": "Modern Architecture",
    "urban design": "Urban Design",
    "landscape architect": "Landscape Architecture",
    "interior design": "Interior Design",
    "architectural model": "Architectural Models and Drawings",
    # Outdoor & Living History
    "living history farm": "Living History Farms",
    "pioneer village": "Pioneer Villages",
    "open-air": "Open-Air Exhibitions",
    "reconstructed": "Reconstructed Historic Sites",
    # Digital & Immersive
    "virtual exhibition": "Virtual Exhibitions",
    "interactive installation": "Interactive Installations",
    "immersive": "Immersive Experiences",
    "multimedia": "Multimedia Displays",
}

# ── Gemini AI enrichment ──────────────────────────────────────────────────────
GEMINI_MODEL       = "gemini-3-pro-preview"  # Gemini 3 Pro for best quality
GEMINI_BATCH_SIZE  = 20                       # institutions per Gemini API call (reduced to avoid truncation)
GEMINI_INTER_BATCH_DELAY = 1.0                # seconds between batches (rate-limit)
# ── OpenAI enrichment ──────────────────────────────────────────────────────
OPENAI_MODEL       = "gpt-4o-mini"       # cost-effective GPT model
OPENAI_BATCH_SIZE  = 30
OPENAI_INTER_BATCH_DELAY = 1.0

# ── LLM test-mode cap ─────────────────────────────────────────────────────
LLM_TEST_MODE_LIMIT = 30  # max institutions processed in test mode