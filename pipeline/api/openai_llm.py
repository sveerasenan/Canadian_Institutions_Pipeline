"""
api/openai_llm.py – OpenAI enrichment for the Canadian Institutions Pipeline.

A single combined pass:

  enrich_and_classify_with_openai(institutions, province)
      → Sends one prompt per batch of 30 that simultaneously assigns
        category / subcategory1 / subcategory2 AND extracts contact person,
        email, phone, coordinates, and website from pre-crawled website text.

API key is loaded from (in order of priority):
  1. OPENAI_API_KEY environment variable
  2. secrets.toml in the project root  →  openai_api_key = "..."

Install the SDK:
  pip install openai>=1.0.0
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import tomllib
from pathlib import Path

logger = logging.getLogger(__name__)


# Generic/departmental email prefixes that are NOT personal contact addresses
_GENERIC_EMAIL_RE = re.compile(
    r"^(info|contact|hello|admin|mail|team|office|reception|general|"
    r"enquiries?|inquiries?|webmaster|support|service|noreply|no-reply|"
    r"museum|gallery|archives?|curator|archivist|volunteer|events?|tours?|tickets?|"
    r"education|membership|donate|donations?|media|press|booking|bookings?|help)\b",
    re.IGNORECASE,
)


def _is_generic_email(email: str) -> bool:
    """Return True if the email local-part looks like a generic/dept address."""
    local = email.split("@")[0]
    return bool(_GENERIC_EMAIL_RE.match(local))


def _append_to_comments(inst, note: str) -> None:
    """Append *note* to inst.comments (semicolon-separated, no duplicates)."""
    if not note:
        return
    existing = [p.strip() for p in inst.comments.split(";") if p.strip()]
    if note not in existing:
        existing.append(note)
        inst.comments = "; ".join(existing)


def _is_weak_website_url(url: str) -> bool:
    low = (url or "").lower()
    return any(s in low for s in (
        ".pdf",
        ".doc",
        ".docx",
        "/files/",
        "/department-update",
        "statcan.gc.ca",
        "tv.action?pid=",
    ))

# ─────────────────────────────────────────────────────────────────────────────
# Lazy import so the module loads without openai installed
# ─────────────────────────────────────────────────────────────────────────────

def _import_openai():
    try:
        from openai import OpenAI
        return OpenAI
    except ImportError:
        raise ImportError(
            "openai is not installed. Run:  pip install openai>=1.0.0"
        )


# ─────────────────────────────────────────────────────────────────────────────
# API key loading
# ─────────────────────────────────────────────────────────────────────────────

_SECRETS_PATH = Path(__file__).parent.parent / "secrets.toml"


def load_openai_api_key() -> str:
    """
    Load the OpenAI API key.
    Priority:  env var OPENAI_API_KEY  >  secrets.toml  >  raise
    """
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if key:
        return key

    if _SECRETS_PATH.exists():
        with open(_SECRETS_PATH, "rb") as f:
            cfg = tomllib.load(f)
        key = cfg.get("openai_api_key", "").strip()
        if key and key != "YOUR_OPENAI_API_KEY_HERE":
            return key

    raise ValueError(
        "OpenAI API key not found.\n"
        "  Option 1: set the OPENAI_API_KEY environment variable.\n"
        "  Option 2: edit  secrets.toml  and set  openai_api_key = 'your-key'"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Allowed vocabulary (mirrors config.py — imported at call time to avoid
# circular imports at module load)
# ─────────────────────────────────────────────────────────────────────────────

def _get_vocab():
    from config import (
        CATEGORIES,
        SUBCATEGORY2_OPTIONS,
        SUBCATEGORY1_BY_CATEGORY,
    )
    sub1 = sorted({v for lst in SUBCATEGORY1_BY_CATEGORY.values() for v in lst})
    return CATEGORIES, sub1, SUBCATEGORY2_OPTIONS


# ─────────────────────────────────────────────────────────────────────────────
# Prompt builder
# ─────────────────────────────────────────────────────────────────────────────

def _build_combined_prompt(batch: list[dict]) -> str:
    category_list, sub1_list, sub2_list = _get_vocab()
    allowed_cat  = json.dumps(category_list)
    allowed_sub1 = json.dumps(sub1_list)
    allowed_sub2 = json.dumps(sub2_list)
    input_json   = json.dumps(batch, ensure_ascii=False, indent=2)

    return f"""You are an expert data classifier and contact extractor for Canadian cultural institutions.

For each institution in the JSON array below, perform TWO tasks:

TASK 1 – CLASSIFY (use ONLY values from the allowed lists):
  - "category"     – from the Category list
  - "subcategory1" – from the Subcategory1 list
  - "subcategory2" – from the Subcategory2 list

TASK 2 – EXTRACT CONTACTS (from "website_text", which may be either detailed
    scraped website context OR minimal context with only institution name and
    province; also use "website_url" and general knowledge if text is limited):
  - "contact_first_name"  : first name of the primary contact person
  - "contact_last_name"   : last name of the primary contact person
  - "designation"         : job title (e.g. Director, Curator, Board Member,
                            President, Vice President, CEO, Chair, Treasurer)
  - "direct_email"        : PERSONAL/DIRECT email of the contact person;
                            prefer a named/personal address (e.g. john@museum.ca)
                            over a generic one (info@, contact@, etc.)
  - "phone_number"        : phone formatted as (XXX) XXX-XXXX
  - "phone_extension"     : numeric extension if present, else ""
  - "latitude"            : decimal latitude (null if unknown)
  - "longitude"           : decimal longitude (null if unknown)
  - "website"             : full URL including https://
  - "additional_emails"   : list of any OTHER email addresses found (not the
                            primary); if the only email is a generic one and a
                            personal email exists, the generic one goes here
  - "additional_phones"   : list of any OTHER phone numbers found (not the primary), formatted as (XXX) XXX-XXXX
  - "additional_websites" : list of any OTHER website URLs found (not the primary)

ALLOWED CLASSIFICATION LISTS
Category list: {allowed_cat}
Subcategory1 list: {allowed_sub1}
Subcategory2 list: {allowed_sub2}

RULES
- Classification: use ONLY values from the allowed lists. Do not invent new values.
- Contacts: return "" for any field you cannot find. Return null for lat/lon if unknown.
- Do NOT fabricate emails, phone numbers, or contact names.
- If input context is minimal (e.g., only name + province), use strict high-confidence mode:
    - Do NOT guess contact details from similarly named towns/municipalities/businesses.
    - Only return phone/email/facebook/website if you are highly confident they belong to THIS exact institution.
    - If confidence is uncertain or sources conflict, return "" for those contact fields.
- For Facebook specifically:
    - Prefer canonical full page URLs from authoritative sources.
    - Do NOT infer a Facebook handle from institution/town name patterns.
    - Do NOT return generic regional/government/tourism Facebook pages unless they are clearly the institution's page.
- Keep the "name" field unchanged from the input.
- Return ONLY a JSON object with a single key "results" whose value is the array.
  Example: {{"results": [{{"name": "...", "category": "...", ...}}]}}

INPUT:
{input_json}

OUTPUT (JSON object with "results" key only):"""


# ─────────────────────────────────────────────────────────────────────────────
# OpenAI call helper
# ─────────────────────────────────────────────────────────────────────────────

def _call_openai(prompt: str, model_name: str) -> list[dict]:
    """Send *prompt* to OpenAI and return the parsed results list."""
    OpenAI = _import_openai()

    try:
        key = load_openai_api_key()
    except ValueError as exc:
        logger.error("[OpenAI] %s", exc)
        return []

    client = OpenAI(api_key=key)

    try:
        response = client.chat.completions.create(
            model=model_name,
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
            temperature=0,
        )
        raw = response.choices[0].message.content or ""
        data = json.loads(raw.strip())

        # Unwrap the "results" wrapper
        if isinstance(data, dict) and "results" in data:
            results = data["results"]
        elif isinstance(data, list):
            results = data
        else:
            logger.warning("[OpenAI] Unexpected response shape: %s", type(data))
            return []

        return results if isinstance(results, list) else []

    except json.JSONDecodeError as exc:
        logger.error("[OpenAI] JSON parse error: %s", exc)
        return []
    except Exception as exc:  # noqa: BLE001
        logger.error("[OpenAI] API error: %s", exc)
        return []


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def enrich_and_classify_with_openai(
    institutions,
    province: str,
    *,
    batch_size: int = 30,
    model_name: str = "gpt-4o-mini",
    inter_batch_delay: float = 1.0,
) -> None:
    """
    Single combined OpenAI pass: classify subcategories AND extract contacts.

    Must run AFTER the website enrichment stage so that
    ``inst.website_text`` is populated.

    Updates in-place:
      category, subcategory1, subcategory2,
      contact_first_name, contact_last_name, designation,
      direct_email, phone_number, phone_extension,
      latitude, longitude, website_url, website_available,
      status, llm_enhanced

    Parameters
    ----------
    institutions      : list[Institution] – modified in-place
    province          : Province name (context for the LLM)
    batch_size        : Records per OpenAI API call (default 30)
    model_name        : OpenAI model identifier (default gpt-4o-mini)
    inter_batch_delay : Seconds to wait between batch requests
    """
    from config import SUBCATEGORY1_BY_CATEGORY, SUBCATEGORY2_OPTIONS

    category_list, sub1_list, sub2_list = _get_vocab()

    # Skip Gold records - they already have complete contact data
    non_gold_institutions = [inst for inst in institutions if inst.status != "Gold"]
    skipped_gold = len(institutions) - len(non_gold_institutions)
    
    if skipped_gold > 0:
        logger.info(
            "[OpenAI] Skipping %d Gold records (already complete)",
            skipped_gold,
        )

    total = len(non_gold_institutions)
    logger.info(
        "[OpenAI] Combined classify+enrich: %d institutions in batches of %d",
        total, batch_size,
    )

    for start in range(0, total, batch_size):
        batch_insts = non_gold_institutions[start : start + batch_size]

        batch_input = [
            {
                "name":              inst.museum_name,
                "province":          province,
                "existing_category": inst.category,
                "website_url":       inst.website_url,
                "osm_tags": {
                    k: v for k, v in inst.osm_tags.items()
                    if not k.startswith("_")
                },
                "website_text": inst.website_text,
            }
            for inst in batch_insts
        ]

        prompt  = _build_combined_prompt(batch_input)
        results = _call_openai(prompt, model_name)
        result_map: dict[str, dict] = {r.get("name", "").lower(): r for r in results}

        updated = 0
        for inst in batch_insts:
            rec = result_map.get(inst.museum_name.lower())
            if not rec:
                continue

            changed = False

            # ── Classification ────────────────────────────────────────────
            if rec.get("category") in category_list:
                inst.category = rec["category"]
                changed = True
            if rec.get("subcategory1") in sub1_list:
                inst.subcategory1 = rec["subcategory1"]
                changed = True
            if rec.get("subcategory2") in sub2_list:
                inst.subcategory2 = rec["subcategory2"]
                changed = True

            # ── Contact enrichment (backfill only) ────────────────────────
            def _fill(field: str, key: str, label: str | None = None) -> None:
                nonlocal changed
                val = str(rec.get(key) or "").strip()
                if not val:
                    return
                existing = getattr(inst, field)
                if not existing:
                    # Field is empty - fill it
                    setattr(inst, field, val)
                    changed = True
                elif val.lower() != str(existing).lower():
                    # Field already has different data - add LLM finding to comments
                    comment_label = label or f"LLM {field}"
                    _append_to_comments(inst, f"{comment_label}: {val}")
                    changed = True

            _fill("contact_first_name", "contact_first_name", "LLM first name")
            _fill("contact_last_name",  "contact_last_name", "LLM last name")
            _fill("designation",        "designation", "LLM designation")

            # Smart email: prefer personal over generic/info address
            llm_email = str(rec.get("direct_email") or "").strip()
            if llm_email:
                if not inst.direct_email:
                    inst.direct_email = llm_email
                    changed = True
                elif _is_generic_email(inst.direct_email) and not _is_generic_email(llm_email):
                    # Demote the existing generic email to alt and promote personal
                    _append_to_comments(inst, f"Alt emails: {inst.direct_email}")
                    inst.direct_email = llm_email
                    changed = True
                elif llm_email.lower() != inst.direct_email.lower():
                    # Different email found - add to comments
                    _append_to_comments(inst, f"LLM email: {llm_email}")
                    changed = True

            _fill("phone_number",       "phone_number", "LLM phone")
            _fill("phone_extension",    "phone_extension", "LLM ext")

            llm_website = str(rec.get("website") or "").strip()
            if llm_website:
                if not inst.website_url:
                    inst.website_url = llm_website
                    changed = True
                elif _is_weak_website_url(inst.website_url) and llm_website.lower() != inst.website_url.lower():
                    _append_to_comments(inst, f"Replaced weak website: {inst.website_url}")
                    inst.website_url = llm_website
                    changed = True
                elif llm_website.lower() != inst.website_url.lower():
                    _append_to_comments(inst, f"LLM website: {llm_website}")
                    changed = True

            # ── Additional emails / phones / websites → comments ─────────
            def _extras_to_comments(key: str, label: str) -> None:
                nonlocal changed
                items = rec.get(key)
                if not isinstance(items, list):
                    return
                extras = [str(v).strip() for v in items if str(v).strip()]
                if extras:
                    _append_to_comments(inst, f"{label}: {', '.join(extras)}")
                    changed = True

            _extras_to_comments("additional_emails",   "LLM alt emails")
            _extras_to_comments("additional_phones",   "LLM alt phones")
            _extras_to_comments("additional_websites", "LLM alt websites")

            # ── Coordinates (LLM priority - more accurate than OSM centerpoint) ────
            llm_lat = rec.get("latitude")
            llm_lon = rec.get("longitude")
            
            if llm_lat and llm_lon:
                try:
                    new_lat = float(llm_lat)
                    new_lon = float(llm_lon)
                    
                    # Use LLM coordinates if we don't have any, or if they differ significantly
                    if inst.latitude is None or inst.longitude is None:
                        inst.latitude = new_lat
                        inst.longitude = new_lon
                        logger.debug("[OpenAI] %s: LLM coordinates filled (%.6f, %.6f)", inst.museum_name[:40], new_lat, new_lon)
                        changed = True
                    else:
                        # Check if LLM coordinates differ from OSM (likely more accurate)
                        lat_diff = abs(new_lat - (inst.latitude or 0))
                        lon_diff = abs(new_lon - (inst.longitude or 0))
                        if lat_diff > 0.0001 or lon_diff > 0.0001:  # ~11 meters
                            logger.debug(
                                "[OpenAI] %s: LLM coordinates differ: OSM=(%.6f, %.6f) LLM=(%.6f, %.6f) - using LLM",
                                inst.museum_name[:40],
                                inst.latitude, inst.longitude,
                                new_lat, new_lon
                            )
                            inst.latitude = new_lat
                            inst.longitude = new_lon
                            changed = True
                except (TypeError, ValueError):
                    pass

            # Recompute derived fields
            if changed:
                inst.llm_enhanced    = "Yes"
                inst.website_available = "Yes" if inst.website_url else "No"
                has_contact  = bool(inst.contact_first_name or inst.contact_last_name)
                has_email    = bool(inst.direct_email)
                has_facebook = bool(inst.facebook_url)
                if has_contact and has_email:
                    inst.status = "Gold"
                elif has_facebook:
                    inst.status = "Silver"
                else:
                    inst.status = "Bronze"
                updated += 1

        logger.info(
            "[OpenAI] Batch %d–%d: %d/%d updated",
            start + 1, min(start + batch_size, total), updated, len(batch_insts),
        )

        if start + batch_size < total:
            time.sleep(inter_batch_delay)
