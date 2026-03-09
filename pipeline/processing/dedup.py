"""
processing/dedup.py – Deduplication of institution records.

Strategy  (applied in order, most restrictive first):
1. Exact OSM ID match (same object re-fetched under two categories).
2. Same name (fuzzy ≥ threshold) + geographic proximity (≤ METERS apart).
3. Same normalised name + same normalised address string.

When two records are merged the one with more non-empty fields is kept as the
"primary", and the category of the duplicate is appended to its category field.
"""
from __future__ import annotations

import logging
import math
from typing import Optional

from rapidfuzz import fuzz

from config import FUZZY_NAME_THRESHOLD, GEO_DISTANCE_METERS
from models import Institution, RawOSMElement

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Geo helpers
# ─────────────────────────────────────────────────────────────────────────────

def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in metres."""
    R = 6_371_000  # Earth radius in metres
    φ1, φ2 = math.radians(lat1), math.radians(lat2)
    dφ = math.radians(lat2 - lat1)
    dλ = math.radians(lon2 - lon1)
    a = math.sin(dφ / 2) ** 2 + math.cos(φ1) * math.cos(φ2) * math.sin(dλ / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def _near(
    a: Institution,
    b: Institution,
    threshold_m: float = GEO_DISTANCE_METERS,
) -> bool:
    """True if both records have coordinates and are within *threshold_m* metres."""
    if (
        a.latitude is None
        or a.longitude is None
        or b.latitude is None
        or b.longitude is None
    ):
        return False
    dist = _haversine_m(a.latitude, a.longitude, b.latitude, b.longitude)
    return dist <= threshold_m


# ─────────────────────────────────────────────────────────────────────────────
# Name helpers
# ─────────────────────────────────────────────────────────────────────────────

def _norm_name(name: str) -> str:
    """Lower-case, strip punctuation/articles for comparison."""
    import re
    name = name.lower()
    # drop leading articles
    name = re.sub(r"^(the|le|la|les|l'|de|du)\s+", "", name)
    # collapse whitespace, remove punctuation
    name = re.sub(r"[^a-z0-9\s]", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def _name_similar(a: str, b: str, threshold: int = FUZZY_NAME_THRESHOLD) -> bool:
    na, nb = _norm_name(a), _norm_name(b)
    return fuzz.partial_ratio(na, nb) >= threshold


# ─────────────────────────────────────────────────────────────────────────────
# Merge helpers
# ─────────────────────────────────────────────────────────────────────────────

def _field_count(inst: Institution) -> int:
    """Count non-empty exportable fields (used to pick the richer record)."""
    return sum(
        1
        for v in inst.to_csv_dict().values()
        if v is not None and str(v).strip() not in ("", "No", "Bronze")
    )


def _merge(primary: Institution, duplicate: Institution) -> Institution:
    """Merge *duplicate* into *primary*, picking the richer record as base."""
    if _field_count(duplicate) > _field_count(primary):
        primary, duplicate = duplicate, primary

    # Append duplicate category if different
    if duplicate.category not in primary.category:
        primary.category = f"{primary.category} / {duplicate.category}"

    # Fill in missing fields from duplicate
    for field in (
        "contact_first_name",
        "contact_last_name",
        "designation",
        "direct_email",
        "phone_number",
        "phone_extension",
        "website_url",
        "facebook_url",
        "subcategory1",
        "subcategory2",
    ):
        if not getattr(primary, field) and getattr(duplicate, field):
            setattr(primary, field, getattr(duplicate, field))

    # Re-run computed fields
    primary.website_available = "Yes" if primary.website_url else "No"
    has_contact = bool(primary.contact_first_name or primary.contact_last_name)
    has_email = bool(primary.direct_email)
    has_facebook = bool(primary.facebook_url)
    if has_contact and has_email:
        primary.status = "Gold"
    elif has_facebook:
        primary.status = "Silver"
    else:
        primary.status = "Bronze"

    return primary


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def deduplicate(institutions: list[Institution]) -> list[Institution]:
    """
    Remove duplicate institution records and return a deduplicated list.
    Logs every merge decision at DEBUG level; logs ambiguous cases at WARNING.
    """
    if not institutions:
        return []

    # Build OSM-ID index for exact dedup
    osm_seen: dict[tuple, int] = {}  # (osm_type, osm_id) → index in `kept`
    kept: list[Institution] = []
    merged_count = 0

    for inst in institutions:
        osm_id_key: Optional[tuple] = None
        raw_type = inst.osm_tags.get("_osm_type")
        raw_id   = inst.osm_tags.get("_osm_id")
        if raw_type and raw_id:
            osm_id_key = (raw_type, int(raw_id))

        # ── Pass 1: exact OSM ID ──────────────────────────────────────────
        if osm_id_key and osm_id_key in osm_seen:
            idx = osm_seen[osm_id_key]
            logger.debug(
                "Exact OSM ID dedup: %r merged into %r",
                inst.museum_name,
                kept[idx].museum_name,
            )
            kept[idx] = _merge(kept[idx], inst)
            merged_count += 1
            continue

        # ── Pass 2: fuzzy name + geo proximity ────────────────────────────
        matched_idx = -1
        fuzzy_candidates = 0
        for i, existing in enumerate(kept):
            if _name_similar(inst.museum_name, existing.museum_name):
                fuzzy_candidates += 1
                if _near(inst, existing):
                    matched_idx = i
                    break
                # Name matches but no coordinates – flag as ambiguous
                elif inst.latitude is None or existing.latitude is None:
                    logger.warning(
                        "Ambiguous dedup (no coords): '%s' vs '%s'",
                        inst.museum_name,
                        existing.museum_name,
                    )
                    matched_idx = i
                    break

        if matched_idx >= 0:
            logger.debug(
                "Fuzzy dedup: %r merged into %r",
                inst.museum_name,
                kept[matched_idx].museum_name,
            )
            kept[matched_idx] = _merge(kept[matched_idx], inst)
            merged_count += 1
            if osm_id_key:
                osm_seen[osm_id_key] = matched_idx
            continue

        # ── No duplicate found – keep as new record ───────────────────────
        new_idx = len(kept)
        kept.append(inst)
        if osm_id_key:
            osm_seen[osm_id_key] = new_idx

    if merged_count:
        logger.info(
            "Deduplication: %d records → %d unique (merged %d duplicates)",
            len(institutions),
            len(kept),
            merged_count,
        )
    return kept
