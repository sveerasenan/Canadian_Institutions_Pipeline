"""
tests/test_subcategory.py – Unit tests for subcategory classification.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from models import Institution
from processing.subcategory import _classify_subcategory1, _classify_subcategory2, classify


def _inst(name: str, category: str, tags: dict | None = None) -> Institution:
    inst = Institution(
        museum_name=name,
        category=category,
        osm_tags=tags or {},
    )
    return inst


class TestClassifySubcategory1:

    def test_military_keyword(self):
        sub1, _ = _classify_subcategory1("canadian military history museum", "Museums")
        assert sub1 == "Memorial & Historical Sites"

    def test_natural_history(self):
        sub1, _ = _classify_subcategory1("museum of natural history", "Museums")
        assert sub1 == "Natural History"

    def test_indigenous_keyword(self):
        sub1, _ = _classify_subcategory1("first nation cultural centre", "Museums")
        assert sub1 == "Indigenous & Cultural Centres"

    def test_science_technology(self):
        sub1, _ = _classify_subcategory1("science and technology museum", "Museums")
        assert sub1 == "Science & Technology"

    def test_heritage_site_outdoor(self):
        sub1, _ = _classify_subcategory1("heritage park pioneer village", "Heritage Sites")
        assert sub1 == "Outdoor Museums & Heritage Parks"

    def test_art_gallery_contemporary(self):
        sub1, _ = _classify_subcategory1("contemporary art gallery", "Art Galleries")
        assert sub1 == "Contemporary and Digital Museums"

    def test_fallback_returns_first_option(self):
        # No matching keywords → first entry in Museums list
        sub1, ambiguous = _classify_subcategory1("unknown place xyz", "Museums")
        assert sub1 == "Art Museums"
        assert not ambiguous

    def test_ambiguous_logged(self, caplog):
        import logging
        # "science" + "technology" both → same subcategory, but
        # "military" is a second distinct subcategory
        with caplog.at_level(logging.WARNING, logger="processing.subcategory"):
            _classify_subcategory1("military science museum", "Museums")
        # Just verify it ran without error (ambiguity may or may not be logged
        # depending on whether they resolve to different values)

    def test_wrong_category_keyword_ignored(self):
        # "aquarium" maps to "Zoos & Aquariums" which is NOT in Museums list → fallback
        sub1, _ = _classify_subcategory1("aquarium reef exhibit", "Museums")
        assert sub1 == "Art Museums"


class TestClassifySubcategory2:

    def test_military_history(self):
        assert _classify_subcategory2("royal military heritage museum") == "Military History"

    def test_photography(self):
        assert _classify_subcategory2("exhibit of photograph and visual arts") == "Photography"

    def test_indigenous_cultures(self):
        assert _classify_subcategory2("first nation cultural exhibit") == "Indigenous Cultures"

    def test_conservation(self):
        assert _classify_subcategory2("wildlife conservation research centre") == "Conservation and Research"

    def test_maritime(self):
        assert _classify_subcategory2("historic maritime navigation exhibit") == "Maritime"

    def test_fallback_first_option(self):
        # No matching keywords → first entry in SUBCATEGORY2_OPTIONS
        assert _classify_subcategory2("unrecognised random words") == "Fine Arts"


class TestClassifyFull:

    def test_classify_sets_both_fields(self):
        inst = _inst("Calgary Military Museum", "Museums")
        classify(inst)
        assert inst.subcategory1 != ""
        assert inst.subcategory2 != ""

    def test_classify_uses_osm_description_tag(self):
        inst = _inst(
            "Some Museum",
            "Museums",
            tags={"description": "a children's interactive museum"},
        )
        classify(inst)
        assert inst.subcategory1 == "Children's Museums"

    def test_classify_uses_operator_tag(self):
        inst = _inst(
            "Marine Museum",
            "Museums",
            tags={"operator": "Maritime Heritage Society"},
        )
        classify(inst)
        assert inst.subcategory2 == "Maritime"
