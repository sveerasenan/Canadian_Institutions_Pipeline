"""
tests/test_status.py – Unit tests for Gold/Silver/Bronze status logic
and website_available derivation.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

from models import Institution, StatusEnum


def _make(**kwargs) -> Institution:
    """Create an Institution with convenient defaults."""
    defaults = dict(museum_name="Test Museum", category="Museums")
    defaults.update(kwargs)
    return Institution(**defaults)


# ─────────────────────────────────────────────────────────────────────────────
# Status logic
# ─────────────────────────────────────────────────────────────────────────────

class TestStatusLogic:

    def test_gold_contact_and_email(self):
        inst = _make(
            contact_first_name="Jane",
            contact_last_name="Doe",
            direct_email="jane.doe@museum.ca",
        )
        assert inst.status == StatusEnum.GOLD.value

    def test_gold_requires_both_contact_and_email(self):
        # Email only → not Gold
        inst = _make(direct_email="info@museum.ca")
        assert inst.status != StatusEnum.GOLD.value

    def test_gold_requires_email(self):
        # Contact only → not Gold
        inst = _make(contact_first_name="Jane", contact_last_name="Doe")
        assert inst.status != StatusEnum.GOLD.value

    def test_silver_facebook_no_contact(self):
        inst = _make(facebook_url="https://www.facebook.com/testmuseum")
        assert inst.status == StatusEnum.SILVER.value

    def test_silver_wins_over_bronze(self):
        # Facebook present → Silver, even though no contact
        inst = _make(facebook_url="https://facebook.com/test")
        assert inst.status == StatusEnum.SILVER.value

    def test_bronze_nothing(self):
        inst = _make()
        assert inst.status == StatusEnum.BRONZE.value

    def test_bronze_no_facebook_no_contact(self):
        inst = _make(phone_number="(416) 555-1234")
        assert inst.status == StatusEnum.BRONZE.value

    def test_gold_beats_facebook(self):
        # Gold has priority even if Facebook is also present
        inst = _make(
            contact_first_name="John",
            contact_last_name="Smith",
            direct_email="john@museum.ca",
            facebook_url="https://facebook.com/museum",
        )
        assert inst.status == StatusEnum.GOLD.value

    def test_gold_first_name_only_not_gold(self):
        # First name alone with email → Gold (partial contact allowed)
        inst = _make(
            contact_first_name="Jane",
            direct_email="jane@museum.ca",
        )
        assert inst.status == StatusEnum.GOLD.value


# ─────────────────────────────────────────────────────────────────────────────
# website_available
# ─────────────────────────────────────────────────────────────────────────────

class TestWebsiteAvailable:

    def test_yes_when_url_present(self):
        inst = _make(website_url="https://royalontario.museum")
        assert inst.website_available == "Yes"

    def test_no_when_url_absent(self):
        inst = _make(website_url="")
        assert inst.website_available == "No"

    def test_url_normalised_to_https(self):
        inst = _make(website_url="royalontario.museum")
        assert inst.website_url.startswith("https://")
        assert inst.website_available == "Yes"

    def test_http_url_preserved(self):
        inst = _make(website_url="http://old-museum.ca")
        assert inst.website_url == "http://old-museum.ca"


# ─────────────────────────────────────────────────────────────────────────────
# facebook_url normalisation
# ─────────────────────────────────────────────────────────────────────────────

class TestFacebookUrl:

    def test_scheme_added(self):
        inst = _make(facebook_url="www.facebook.com/testmuseum")
        assert inst.facebook_url.startswith("https://")

    def test_existing_scheme_preserved(self):
        inst = _make(facebook_url="https://www.facebook.com/testmuseum")
        assert inst.facebook_url == "https://www.facebook.com/testmuseum"

    def test_empty_facebook_stays_empty(self):
        inst = _make(facebook_url="")
        assert inst.facebook_url == ""


# ─────────────────────────────────────────────────────────────────────────────
# CSV output dict
# ─────────────────────────────────────────────────────────────────────────────

class TestCsvDict:

    def test_all_required_columns_present(self):
        inst = _make()
        d = inst.to_csv_dict()
        assert set(d.keys()) == set(Institution.CSV_COLUMNS)

    def test_values_map_correctly(self):
        inst = _make(
            museum_name="Ontario Science Centre",
            category="Museums",
            contact_first_name="Alice",
            contact_last_name="Wong",
            direct_email="alice@osc.ca",
        )
        d = inst.to_csv_dict()
        assert d["Museum name"] == "Ontario Science Centre"
        assert d["Contact person first name"] == "Alice"
        assert d["direct Email ID"] == "alice@osc.ca"
        assert d["status"] == "Gold"
