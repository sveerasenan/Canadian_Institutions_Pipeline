"""
models.py – Pydantic data models for the pipeline.
"""
from __future__ import annotations

from enum import Enum
from typing import ClassVar, Optional

from pydantic import BaseModel, field_validator, model_validator


class StatusEnum(str, Enum):
    GOLD = "Gold"
    SILVER = "Silver"
    BRONZE = "Bronze"


class Institution(BaseModel):
    """Canonical record for a cultural institution."""

    # ── Core identity ──────────────────────────────────────────────────────
    museum_name: str
    category: str
    subcategory1: str = ""
    subcategory2: str = ""

    # ── Contact ────────────────────────────────────────────────────────────
    contact_first_name: str = ""
    contact_last_name: str = ""
    designation: str = ""
    direct_email: str = ""
    phone_number: str = ""
    phone_extension: str = ""

    # ── Geo ────────────────────────────────────────────────────────────────
    latitude: Optional[float] = None
    longitude: Optional[float] = None

    # ── Web ────────────────────────────────────────────────────────────────
    website_url: str = ""
    facebook_url: str = ""
    website_available: str = "No"  # Yes/No

    # ── Pipeline status ────────────────────────────────────────────────────
    status: str = StatusEnum.BRONZE.value

    # ── LLM enrichment tracking ───────────────────────────────────────────
    llm_enhanced: str = "No"   # "Yes" when an LLM updated this record
    website_text: str = ""     # text passed to LLM (from website / Facebook)
    comments: str = ""         # extra emails/phones/URLs found beyond the primary
    # ── Raw OSM tags (not exported to CSV) ────────────────────────────────
    osm_tags: dict = {}

    model_config = {"populate_by_name": True}

    # ── Validators ─────────────────────────────────────────────────────────
    @field_validator("website_url", "facebook_url", mode="before")
    @classmethod
    def ensure_scheme(cls, v: str) -> str:
        if v and not v.startswith(("http://", "https://")):
            return "https://" + v
        return v or ""

    @model_validator(mode="after")
    def compute_derived(self) -> "Institution":
        # website_available
        self.website_available = "Yes" if self.website_url else "No"

        # status
        has_contact = bool(self.contact_first_name or self.contact_last_name)
        has_email = bool(self.direct_email)
        has_facebook = bool(self.facebook_url)

        if has_contact and has_email:
            self.status = StatusEnum.GOLD.value
        elif has_facebook:
            self.status = StatusEnum.SILVER.value
        else:
            self.status = StatusEnum.BRONZE.value

        return self

    # ── CSV export ─────────────────────────────────────────────────────────
    CSV_COLUMNS: ClassVar[list[str]] = [
        "Museum name",
        "category",
        "subcategory1",
        "subcategory2",
        "Contact person first name",
        "Contact person last name",
        "Designation",
        "direct Email ID",
        "Phone Number",
        "extension(phone)",
        "Latitude",
        "Longitude",
        "full url of Website with http",
        "facebook_url",
        "website_available",
        "status",
        "llm_enhanced",
        "website_text",
        "comments",
    ]

    def to_csv_dict(self) -> dict:
        return {
            "Museum name": self.museum_name,
            "category": self.category,
            "subcategory1": self.subcategory1,
            "subcategory2": self.subcategory2,
            "Contact person first name": self.contact_first_name,
            "Contact person last name": self.contact_last_name,
            "Designation": self.designation,
            "direct Email ID": self.direct_email,
            "Phone Number": self.phone_number,
            "extension(phone)": self.phone_extension,
            "Latitude": self.latitude,
            "Longitude": self.longitude,
            "full url of Website with http": self.website_url,
            "facebook_url": self.facebook_url,
            "website_available": self.website_available,
            "status": self.status,
            "llm_enhanced": self.llm_enhanced,
            "website_text": self.website_text,
            "comments": self.comments,
        }


class RawOSMElement(BaseModel):
    """Lightweight wrapper around a single Overpass result element."""

    osm_type: str       # node | way | relation
    osm_id: int
    lat: Optional[float] = None
    lon: Optional[float] = None
    tags: dict = {}
