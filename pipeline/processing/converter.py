"""
processing/converter.py – Converts RawOSMElement → Institution.

Handles:
- OSM tag -> field mapping (name, address, phone, website, etc.)
- Phone normalisation (number + extension)
- URL normalisation (ensure http/https prefix)
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from models import Institution, RawOSMElement

_PHONE_RE = re.compile(
    r"(\+?1[\s.\-]?)?(\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4})"
    r"(?:\s*(?:ext|x|ext\.)\s*(\d{1,5}))?",
    re.IGNORECASE,
)

_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")


def _normalise_phone(raw: str) -> tuple[str, str]:
    """Return (formatted_number, extension)."""
    if not raw:
        return "", ""
    m = _PHONE_RE.search(raw)
    if not m:
        return raw.strip(), ""
    digits = re.sub(r"\D", "", m.group(2))
    ext = (m.group(3) or "").strip()
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}", ext
    if len(digits) == 11 and digits[0] == "1":
        return f"({digits[1:4]}) {digits[4:7]}-{digits[7:]}", ext
    return raw.strip(), ext


def _normalise_url(url: str) -> str:
    if not url:
        return ""
    url = url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    try:
        parsed = urlparse(url)
        return parsed.geturl()
    except Exception:  # noqa: BLE001
        return url


def _normalise_email(raw: str) -> str:
    if not raw:
        return ""

    value = raw.strip()
    if value.lower().startswith("mailto:"):
        value = value[7:]
    value = value.split("?", 1)[0].strip()

    for chunk in re.split(r"[;,\s]+", value):
        token = chunk.strip().strip("<>()[]{}\"'")
        if _EMAIL_RE.fullmatch(token):
            return token
    return ""


def osm_to_institution(el: RawOSMElement) -> Institution:
    """Convert a single OSM element into an Institution record."""
    tags = el.tags
    category = tags.get("_category", "")

    name = (
        tags.get("name:en")
        or tags.get("name")
        or tags.get("official_name")
        or "Unknown"
    )

    phone_raw = tags.get("phone") or tags.get("contact:phone") or ""
    phone_number, phone_ext = _normalise_phone(phone_raw)

    website_raw = (
        tags.get("website")
        or tags.get("contact:website")
        or tags.get("url")
        or ""
    )
    website_url = _normalise_url(website_raw)

    email_raw = (
        tags.get("contact:email")
        or tags.get("email")
        or tags.get("contact:e-mail")
        or tags.get("e-mail")
        or ""
    )
    direct_email = _normalise_email(email_raw)

    facebook_raw = (
        tags.get("contact:facebook")
        or tags.get("facebook")
        or tags.get("social:facebook")
        or tags.get("contact:social_facebook")
        or ""
    )
    facebook_url = _normalise_url(facebook_raw) if facebook_raw else ""
    # Guard: only accept facebook.com URLs
    if facebook_url and "facebook.com" not in facebook_url:
        facebook_url = ""

    return Institution(
        museum_name=name,
        category=category,
        direct_email=direct_email,
        phone_number=phone_number,
        phone_extension=phone_ext,
        website_url=website_url,
        facebook_url=facebook_url,
        latitude=el.lat,
        longitude=el.lon,
        osm_tags={
            **tags,
            "_osm_type": el.osm_type,
            "_osm_id": el.osm_id,
        },
    )


def convert_all(elements: list[RawOSMElement]) -> list[Institution]:
    return [osm_to_institution(el) for el in elements]
