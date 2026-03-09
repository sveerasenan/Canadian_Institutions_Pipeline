"""
tests/test_dedup.py – Unit tests for the deduplication logic.
"""
import sys
from pathlib import Path

# Ensure project root is on path
sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

from models import Institution
from processing.dedup import (
    _haversine_m,
    _name_similar,
    _norm_name,
    deduplicate,
)


# ─────────────────────────────────────────────────────────────────────────────
# Helper factories
# ─────────────────────────────────────────────────────────────────────────────

def make_inst(
    name: str,
    category: str = "Museums",
    lat: float | None = 43.65,
    lon: float | None = -79.38,
    email: str = "",
    first: str = "",
    last: str = "",
    facebook: str = "",
    website: str = "",
    osm_type: str = "node",
    osm_id: int = 0,
) -> Institution:
    inst = Institution(
        museum_name=name,
        category=category,
        latitude=lat,
        longitude=lon,
        direct_email=email,
        contact_first_name=first,
        contact_last_name=last,
        facebook_url=facebook,
        website_url=website,
        osm_tags={"_osm_type": osm_type, "_osm_id": osm_id},
    )
    return inst


# ─────────────────────────────────────────────────────────────────────────────
# Geo helpers
# ─────────────────────────────────────────────────────────────────────────────

class TestHaversine:
    def test_same_point(self):
        assert _haversine_m(43.65, -79.38, 43.65, -79.38) == pytest.approx(0.0, abs=1e-6)

    def test_known_distance(self):
        # Toronto CN Tower ↔ approx 1 km north
        dist = _haversine_m(43.6426, -79.3871, 43.6516, -79.3871)
        assert 900 < dist < 1100

    def test_symmetry(self):
        a = (43.65, -79.38)
        b = (43.70, -79.42)
        assert _haversine_m(*a, *b) == pytest.approx(_haversine_m(*b, *a), rel=1e-6)


# ─────────────────────────────────────────────────────────────────────────────
# Name normalisation
# ─────────────────────────────────────────────────────────────────────────────

class TestNormName:
    def test_strips_leading_the(self):
        assert _norm_name("The Royal Ontario Museum") == "royal ontario museum"

    def test_strips_le(self):
        # _norm_name strips non-ASCII chars; é → empty, leaving a gap
        result = _norm_name("Le Musée d'Art")
        assert "le" not in result          # article stripped
        assert "art" in result             # core word kept

    def test_collapses_whitespace(self):
        # _norm_name collapses multiple spaces to single space
        result = _norm_name("Art   Gallery  of Ontario")
        assert result == "art gallery of ontario"

    def test_removes_punctuation(self):
        name = _norm_name("St. John's Heritage Museum")
        assert "." not in name
        assert "'" not in name


class TestNameSimilar:
    def test_exact(self):
        assert _name_similar("Royal Ontario Museum", "Royal Ontario Museum")

    def test_typo(self):
        assert _name_similar("Royal Ontario Museum", "Royal Ontaro Museum")

    def test_article_stripped(self):
        assert _name_similar("The Art Gallery of Ontario", "Art Gallery of Ontario")

    def test_different_names(self):
        assert not _name_similar("Royal Ontario Museum", "Niagara Falls Aquarium")


# ─────────────────────────────────────────────────────────────────────────────
# Deduplicate function
# ─────────────────────────────────────────────────────────────────────────────

class TestDeduplicate:

    def test_empty_list(self):
        assert deduplicate([]) == []

    def test_no_duplicates(self):
        insts = [
            make_inst("Museum A", osm_id=1),
            make_inst("Museum B", lat=43.70, lon=-79.40, osm_id=2),
        ]
        result = deduplicate(insts)
        assert len(result) == 2

    def test_exact_osm_id_dedup(self):
        a = make_inst("Royal Ontario Museum", osm_id=123)
        b = make_inst("Royal Ontario Museum", osm_id=123, category="Art Galleries")
        result = deduplicate([a, b])
        assert len(result) == 1

    def test_fuzzy_name_geo_dedup(self):
        # Same location, similar names
        a = make_inst("The ROM", lat=43.6677, lon=-79.3948)
        b = make_inst("ROM", lat=43.6678, lon=-79.3947)
        result = deduplicate([a, b])
        assert len(result) == 1

    def test_same_name_far_apart_not_merged(self):
        # Two different institutions with the same name in different cities
        a = make_inst("City Museum", lat=43.65, lon=-79.38)
        b = make_inst("City Museum", lat=45.42, lon=-75.69)  # Ottawa
        result = deduplicate([a, b])
        assert len(result) == 2

    def test_merge_preserves_richer_record(self):
        # `b` has email; `a` does not – merged record should have the email
        a = make_inst("Art Gallery of Ontario", osm_id=99)
        b = make_inst("Art Gallery of Ontario", email="info@ago.ca", osm_id=99)
        result = deduplicate([a, b])
        assert len(result) == 1
        assert result[0].direct_email == "info@ago.ca"

    def test_category_merged_into_combined(self):
        a = make_inst("Heritage Museum", category="Museums", osm_id=55)
        b = make_inst("Heritage Museum", category="Heritage Sites", osm_id=55)
        result = deduplicate([a, b])
        assert len(result) == 1
        assert "Museums" in result[0].category
        assert "Heritage Sites" in result[0].category

    def test_three_records_two_unique(self):
        insts = [
            make_inst("Museum A", osm_id=1),
            make_inst("Museum A", osm_id=1),  # duplicate
            make_inst("Museum B", lat=45.0, lon=-73.0, osm_id=2),
        ]
        result = deduplicate(insts)
        assert len(result) == 2
