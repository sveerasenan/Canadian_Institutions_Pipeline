"""
processing/subcategory.py – Keyword-based subcategory classification.

Algorithm
---------
1. Combine institution name + OSM description/alt_name tags into a single
   searchable text string.
2. Scan KEYWORD_TO_SUBCATEGORY1 (longest-match-first) to assign subcategory1.
3. If no keyword fires, fall back to the *first* entry under the category's
   subcategory list (deterministic fallback).
4. Same procedure for subcategory2 using KEYWORD_TO_SUBCATEGORY2.
5. Ambiguous cases (multiple conflicting keywords) are logged at WARNING.
"""
from __future__ import annotations

import logging
import re

from config import (
    KEYWORD_TO_SUBCATEGORY1,
    KEYWORD_TO_SUBCATEGORY2,
    SUBCATEGORY1_BY_CATEGORY,
    SUBCATEGORY2_OPTIONS,
)
from models import Institution

logger = logging.getLogger(__name__)

# Pre-sort keywords longest-first so more-specific terms win
_KW1_SORTED = sorted(KEYWORD_TO_SUBCATEGORY1.keys(), key=len, reverse=True)
_KW2_SORTED = sorted(KEYWORD_TO_SUBCATEGORY2.keys(), key=len, reverse=True)


def _search_text(inst: Institution) -> str:
    """Build a lower-case composite text from all relevant OSM tag fields."""
    tags = inst.osm_tags
    parts = [
        inst.museum_name,
        tags.get("description", ""),
        tags.get("alt_name", ""),
        tags.get("operator", ""),
        tags.get("historic", ""),
        tags.get("tourism", ""),
        tags.get("amenity", ""),
    ]
    return " ".join(filter(None, parts)).lower()


def _classify_subcategory1(text: str, category: str) -> tuple[str, bool]:
    """
    Return (subcategory1_value, is_ambiguous).
    is_ambiguous is True when ≥2 non-equal keywords match.
    """
    valid_for_category = set(SUBCATEGORY1_BY_CATEGORY.get(category, []))
    hits: list[str] = []

    for kw in _KW1_SORTED:
        if re.search(r"\b" + re.escape(kw) + r"\b", text):
            candidate = KEYWORD_TO_SUBCATEGORY1[kw]
            # Only keep if the candidate belongs to this category's subcategories
            if candidate in valid_for_category and candidate not in hits:
                hits.append(candidate)

    if not hits:
        # Deterministic fallback: first entry in the category list
        fallback = (SUBCATEGORY1_BY_CATEGORY.get(category) or [""])[ 0]
        return fallback, False

    if len(hits) > 1:
        return hits[0], True  # most specific (longest keyword) wins

    return hits[0], False


def _classify_subcategory2(text: str) -> str:
    for kw in _KW2_SORTED:
        if re.search(r"\b" + re.escape(kw) + r"\b", text):
            return KEYWORD_TO_SUBCATEGORY2[kw]
    return SUBCATEGORY2_OPTIONS[0]  # fallback = "Public"


def classify(inst: Institution) -> Institution:
    """
    In-place classify subcategory1 and subcategory2 of *inst*.
    Returns the same object (mutated).
    """
    text = _search_text(inst)
    sub1, ambiguous = _classify_subcategory1(text, inst.category)
    sub2 = _classify_subcategory2(text)

    if ambiguous:
        logger.warning(
            "Ambiguous subcategory1 for '%s' (category=%s) – assigned '%s'",
            inst.museum_name,
            inst.category,
            sub1,
        )

    inst.subcategory1 = sub1
    inst.subcategory2 = sub2
    return inst


def classify_all(institutions: list[Institution]) -> list[Institution]:
    """Classify subcategories for every institution in the list."""
    for inst in institutions:
        classify(inst)
    return institutions
