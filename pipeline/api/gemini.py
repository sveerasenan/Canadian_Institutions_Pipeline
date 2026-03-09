"""
api/gemini.py – Google Gemini AI enrichment for the Canadian Institutions Pipeline.

A single combined pass is provided:

  enrich_and_classify_with_gemini(institutions, province)
      → Sends one prompt per batch of 30 that simultaneously assigns
        category / subcategory1 / subcategory2 AND extracts contact person,
        email, phone, coordinates, and website from pre-crawled website text.
        Halves quota usage versus two separate prompts.

API key is loaded from (in order of priority):
  1. GEMINI_API_KEY environment variable
  2. secrets.toml in the project root  →  gemini_api_key = "..."

Install the SDK:
  pip install google-genai
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import tomllib
from pathlib import Path
from typing import Any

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
# Lazy imports so the module loads even without google-generativeai installed
# ─────────────────────────────────────────────────────────────────────────────

def _import_genai():
    try:
        from google import genai
        from google.genai import types
        return genai, types
    except ImportError:
        raise ImportError(
            "google-genai is not installed. "
            "Run:  pip install google-genai"
        )


# ─────────────────────────────────────────────────────────────────────────────
# API key loading
# ─────────────────────────────────────────────────────────────────────────────

_SECRETS_PATH = Path(__file__).parent.parent / "secrets.toml"


def load_gemini_api_key() -> str:
    """
    Load the Gemini API key.
    Priority:  env var GEMINI_API_KEY  >  secrets.toml  >  raise
    """
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        return key

    if _SECRETS_PATH.exists():
        with open(_SECRETS_PATH, "rb") as f:
            cfg = tomllib.load(f)
        key = cfg.get("gemini_api_key", "").strip()
        if key and key != "YOUR_GEMINI_API_KEY_HERE":
            return key

    raise ValueError(
        "Gemini API key not found.\n"
        "  Option 1: set the GEMINI_API_KEY environment variable.\n"
        "  Option 2: edit  secrets.toml  and set  gemini_api_key = 'your-key'"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Vocabulary (loaded from config at call-time to stay in sync)
# ─────────────────────────────────────────────────────────────────────────────

def _get_vocab():
    """Return (category_list, sub1_list, sub2_list) sourced from config."""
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

For each institution in the JSON array below, perform TWO tasks in a single response:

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
  - "facebook_url"        : full Facebook page URL if found (e.g. https://www.facebook.com/museumname)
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
- Respond with ONLY a valid JSON array. No commentary, no markdown fences.

INPUT:
{input_json}

OUTPUT (JSON array only):"""


# ─────────────────────────────────────────────────────────────────────────────
# Gemini call helper
# ─────────────────────────────────────────────────────────────────────────────

def _call_gemini(prompt: str, model_name: str) -> list[dict]:
    """
    Send *prompt* to Gemini and parse the JSON array response.
    Returns an empty list on failure.
    """
    genai, types = _import_genai()

    try:
        key = load_gemini_api_key()
    except ValueError as exc:
        logger.error("[Gemini] %s", exc)
        return []

    client = genai.Client(api_key=key)

    # Log the prompt being sent
    logger.info("[Gemini] ── Sending Prompt to %s ──", model_name)
    logger.info("[Gemini] Prompt length: %d characters", len(prompt))
    logger.info("[Gemini] Prompt (first 1000 chars):\n%s...", prompt[:1000])
    if len(prompt) > 2000:
        logger.info("[Gemini] Prompt (last 500 chars):\n...%s", prompt[-500:])

    try:
        response = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0,
                max_output_tokens=8192,  # Ensure we get full response
            ),
        )
        raw = response.text.strip()
        
        # Log the raw response received
        logger.info("[Gemini] ── Received Response ──")
        logger.info("[Gemini] Response length: %d characters", len(raw))
        logger.info("[Gemini] Response (first 1000 chars):\n%s...", raw[:1000])

        # Strip optional markdown fences
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
            raw = raw.strip()

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            # Log truncated response for debugging
            logger.error("[Gemini] JSON parse error: %s", exc)
            logger.error("[Gemini] Raw response (first 500 chars): %s...", raw[:500])
            logger.error("[Gemini] Raw response (last 500 chars): ...%s", raw[-500:])
            
            # Try to salvage partial JSON by finding complete records
            # Look for the last complete object in the array
            try:
                last_complete = raw.rfind("},")
                if last_complete > 0:
                    truncated = raw[:last_complete + 1] + "]"
                    logger.warning("[Gemini] Attempting to parse truncated JSON...")
                    data = json.loads(truncated)
                    logger.info("[Gemini] Successfully recovered %d records from truncated response", len(data))
                else:
                    return []
            except Exception:
                return []
        
        if isinstance(data, list):
            return data
        logger.warning("[Gemini] Unexpected response shape: %s", type(data))
        return []

    except Exception as exc:  # noqa: BLE001
        logger.error("[Gemini] API error: %s", exc)
        return []


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def enrich_and_classify_with_gemini(
    institutions,
    province: str,
    *,
    batch_size: int = 30,
    model_name: str = "gemini-3-pro-preview",
    inter_batch_delay: float = 1.0,
) -> None:
    """
    Single combined Gemini pass: classify subcategories AND extract contact
    details in ONE API call per batch, halving quota usage versus two passes.

    Must run AFTER the website enrichment stage so that
    ``inst.website_text`` is populated.

    Updates in-place:
      category, subcategory1, subcategory2,
      contact_first_name, contact_last_name, designation,
      direct_email, phone_number, phone_extension,
      latitude, longitude, website_url, website_available, status,
      llm_enhanced

    Parameters
    ----------
    institutions      : list[Institution] – modified in-place
    province          : Province name (context for Gemini)
    batch_size        : Records per Gemini API call (default 30)
    model_name        : Gemini model identifier
    inter_batch_delay : Seconds to wait between batch requests
    """
    category_list, sub1_list, sub2_list = _get_vocab()

    # Skip Gold records - they already have complete contact data
    non_gold_institutions = [inst for inst in institutions if inst.status != "Gold"]
    skipped_gold = len(institutions) - len(non_gold_institutions)
    
    if skipped_gold > 0:
        logger.info(
            "[Gemini] Skipping %d Gold records (already complete)",
            skipped_gold,
        )

    total = len(non_gold_institutions)
    logger.info(
        "[Gemini] Combined classify+enrich: %d institutions in batches of %d",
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
        results = _call_gemini(prompt, model_name)

        # Build name → result lookup (case-insensitive)
        result_map: dict[str, dict] = {r.get("name", "").lower(): r for r in results}

        # Log LLM results for analysis
        logger.info("[Gemini] ── LLM Results ──")
        for inst in batch_insts:
            rec = result_map.get(inst.museum_name.lower())
            if rec:
                logger.info(
                    "[Gemini] %s: category=%s, sub1=%s, sub2=%s, contact=%s %s, email=%s, fb=%s, lat=%s, lon=%s",
                    inst.museum_name[:40],
                    rec.get("category", ""),
                    rec.get("subcategory1", ""),
                    rec.get("subcategory2", ""),
                    rec.get("contact_first_name", ""),
                    rec.get("contact_last_name", ""),
                    rec.get("direct_email", ""),
                    rec.get("facebook_url", "")[:50] if rec.get("facebook_url") else "",
                    rec.get("latitude", ""),
                    rec.get("longitude", ""),
                )

        updated = 0
        for inst in batch_insts:
            rec = result_map.get(inst.museum_name.lower())
            if not rec:
                continue

            changed = False

            # ── Classification (LLM takes priority - always overwrite) ──────
            llm_cat = rec.get("category")
            llm_sub1 = rec.get("subcategory1")
            llm_sub2 = rec.get("subcategory2")
            
            if llm_cat and llm_cat in category_list:
                if inst.category != llm_cat:
                    logger.debug("  [LLM Override] %s: category %s → %s", inst.museum_name, inst.category, llm_cat)
                inst.category = llm_cat
                changed = True
            if llm_sub1 and llm_sub1 in sub1_list:
                if inst.subcategory1 != llm_sub1:
                    logger.debug("  [LLM Override] %s: subcategory1 %s → %s", inst.museum_name, inst.subcategory1, llm_sub1)
                inst.subcategory1 = llm_sub1
                changed = True
            if llm_sub2 and llm_sub2 in sub2_list:
                if inst.subcategory2 != llm_sub2:
                    logger.debug("  [LLM Override] %s: subcategory2 %s → %s", inst.museum_name, inst.subcategory2, llm_sub2)
                inst.subcategory2 = llm_sub2
                changed = True

            # ── Contact enrichment (backfill only, never overwrite) ───────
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
            _fill("facebook_url",       "facebook_url", "LLM Facebook")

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

            # ── Coordinates (LLM priority - more accurate than OSM centerpoint) ───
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
                        logger.debug("[Gemini] %s: LLM coordinates filled (%.6f, %.6f)", inst.museum_name[:40], new_lat, new_lon)
                        changed = True
                    else:
                        # Check if LLM coordinates differ from OSM (likely more accurate)
                        lat_diff = abs(new_lat - (inst.latitude or 0))
                        lon_diff = abs(new_lon - (inst.longitude or 0))
                        if lat_diff > 0.0001 or lon_diff > 0.0001:  # ~11 meters
                            logger.debug(
                                "[Gemini] %s: LLM coordinates differ: OSM=(%.6f, %.6f) LLM=(%.6f, %.6f) - using LLM",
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
            "[Gemini] Batch %d–%d: %d/%d updated",
            start + 1, min(start + batch_size, total), updated, len(batch_insts),
        )

        if start + batch_size < total:
            time.sleep(inter_batch_delay)
