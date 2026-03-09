"""
pipeline.py – Top-level orchestrator: fetch → convert → dedup → classify → enrich.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Optional

from api.overpass import fetch_institutions as fetch_overpass
from api.wikipedia import fetch_wikipedia_museums
from models import Institution
from processing.converter import convert_all
from processing.dedup import deduplicate
from processing.enrichment import enrich_all
from processing.subcategory import classify_all

logger = logging.getLogger(__name__)


def run_pipeline(
    province: str,
    categories: list[str] | None = None,
    *,
    use_cache: bool = True,
    skip_enrichment: bool = False,
    disable_playwright: bool = False,
    use_wikipedia: bool = True,
    wiki_fetch_details: bool = False,
    use_gemini: bool = False,
    llm_provider: str = "gemini",   # "gemini" or "openai"
    gemini_model: str | None = None,  # specific Gemini model to use
    test_mode: bool = False,         # if True, cap at LLM_TEST_MODE_LIMIT records
    use_google_places: bool = False, # if True, use Google Places API instead of Overpass
    skip_manitoba_travel_scan: bool = False,
    detailed_website_text: bool = False,
    progress_callback: Optional[Callable[[str, int, int], None]] = None,
    state_callback: Optional[Callable[[list[Institution]], None]] = None,
) -> list[Institution]:
    """
    Full pipeline:
      1.  Fetch raw OSM elements from Overpass or Google Places (or cache)
      1b. Supplement with Wikipedia museum list (optional)
      2.  Convert to Institution objects
      3.  Deduplicate
      4.  Classify subcategories (keyword-based)
      5.  Enrich from websites / Facebook (optional, stores website_text)
      5b. LLM combined classify + contact enrichment (optional)

    Parameters
    ----------
    province           : Canadian province name
    categories         : List of category strings; None = all
    use_cache          : Use sqlite cache for API responses
    skip_enrichment    : Skip the web-crawl enrichment stage
    disable_playwright : Disable Playwright browser for JS rendering (Python 3.13 fix)
    use_wikipedia      : Supplement Overpass with Wikipedia museum list
    wiki_fetch_details : Also look up each Wikipedia article for coords/website
    use_gemini         : Enable LLM AI combined classify+enrich pass
    llm_provider       : "gemini" (default) or "openai"
    gemini_model       : Specific Gemini model (e.g. "gemini-3-pro-preview")
    test_mode          : Limit institutions to first LLM_TEST_MODE_LIMIT records
    use_google_places  : Use Google Places API instead of Overpass
    skip_manitoba_travel_scan : Skip Manitoba Travel Manitoba directory probing
    detailed_website_text : If True, send detailed scraped website text to LLM
    progress_callback  : Called as (stage_name, current, total)
    state_callback     : Called with current institutions snapshot after major stages
    """

    def _cb(stage: str, cur: int, tot: int) -> None:
        if progress_callback:
            progress_callback(stage, cur, tot)

    def _state(insts: list[Institution]) -> None:
        if state_callback:
            state_callback(insts)

    # Stage 1: Fetch from API (Google Places or Overpass)
    if use_google_places:
        from api.google_places import fetch_institutions as fetch_google
        logger.info("=== Stage 1: Fetch Google Places [%s] ===", province)
        _cb("fetch", 0, 1)
        t0 = time.time()
        raw_elements = fetch_google(province, categories, use_cache=use_cache, test_mode=test_mode)
        _cb("fetch", 1, 1)
        logger.info("Fetched %d raw elements from Google Places (%.1fs)", len(raw_elements), time.time() - t0)
    else:
        logger.info("=== Stage 1: Fetch Overpass [%s] ===", province)
        _cb("fetch", 0, 1)
        t0 = time.time()
        raw_elements = fetch_overpass(province, categories, use_cache=use_cache, test_mode=test_mode)
        _cb("fetch", 1, 1)
        logger.info("Fetched %d raw elements from Overpass (%.1fs)", len(raw_elements), time.time() - t0)

    # Stage 1b: Supplement with Wikipedia (Museums only)
    if use_wikipedia and (categories is None or "Museums" in categories):
        logger.info("=== Stage 1b: Fetch Wikipedia museums [%s] ===", province)
        _cb("wikipedia", 0, 1)
        t0 = time.time()
        wiki_elements = fetch_wikipedia_museums(
            province=province,
            fetch_wiki_details=wiki_fetch_details,
        )
        _cb("wikipedia", 1, 1)
        logger.info("Fetched %d elements from Wikipedia (%.1fs)", len(wiki_elements), time.time() - t0)
        raw_elements = raw_elements + wiki_elements
    else:
        logger.info("=== Stage 1b: Wikipedia skipped ===")

    # ── Stage 2: Convert ──────────────────────────────────────────────────
    logger.info("=== Stage 2: Convert ===")
    t0 = time.time()
    institutions = convert_all(raw_elements)
    logger.info("Converted %d institutions (%.1fs)", len(institutions), time.time() - t0)
    _state(institutions)

    # ── Stage 3: Deduplicate ──────────────────────────────────────────────
    logger.info("=== Stage 3: Dedup ===")
    t0 = time.time()
    institutions = deduplicate(institutions)
    logger.info("After dedup: %d institutions (%.1fs)", len(institutions), time.time() - t0)
    _state(institutions)
    # ── Test mode cap ──────────────────────────────────────────────────
    if test_mode:
        from config import LLM_TEST_MODE_LIMIT
        if len(institutions) > LLM_TEST_MODE_LIMIT:
            logger.info(
                "Test mode: capping %d institutions to first %d",
                len(institutions), LLM_TEST_MODE_LIMIT,
            )
            institutions = institutions[:LLM_TEST_MODE_LIMIT]
    # ── Stage 4: Subcategory classification ───────────────────────────────
    logger.info("=== Stage 4: Subcategory classification ===")
    t0 = time.time()
    institutions = classify_all(institutions)
    logger.info("Classification complete (%.1fs)", time.time() - t0)
    _state(institutions)

    # ── Stage 5: Enrichment (website + Facebook fallback) ─────────────────
    if not skip_enrichment:
        # Include institutions with website/Facebook; optionally include Manitoba
        # records with no URLs only when Travel Manitoba discovery is enabled.
        is_manitoba = province.strip().lower() == "manitoba"
        include_all_manitoba = is_manitoba and not skip_manitoba_travel_scan
        enrichable = [
            i for i in institutions
            if include_all_manitoba or i.website_url or i.facebook_url
        ]
        logger.info(
            "=== Stage 5: Enrichment (%d institutions) ===",
            len(enrichable),
        )

        def _enrich_progress(cur: int, tot: int) -> None:
            _cb("enrich", cur, tot)

        t0 = time.time()
        enrich_all(
            enrichable,
            province=province,
            disable_playwright=disable_playwright,
            skip_manitoba_travel_scan=skip_manitoba_travel_scan,
            progress_callback=_enrich_progress,
        )
        logger.info("Enrichment complete for %d institutions (%.1fs)", len(enrichable), time.time() - t0)
        _state(institutions)
    else:
        logger.info("=== Stage 5: Enrichment skipped ===")

    # ── Stage 5b: LLM combined classify + contact enrichment ──────────────
    if use_gemini:
        if not detailed_website_text:
            logger.info("[LLM] Minimal website_text mode enabled (name + province only)")
            for inst in institutions:
                inst.website_text = (
                    f"Institution: {inst.museum_name}\n"
                    f"Province: {province}"
                )
            _state(institutions)

        _provider = llm_provider.lower()
        logger.info("=== Stage 5b: LLM (%s) combined classify+enrich ===", _provider)
        _cb("gemini", 0, 1)
        t0 = time.time()
        try:
            if _provider == "openai":
                from api.openai_llm import enrich_and_classify_with_openai
                from config import OPENAI_BATCH_SIZE, OPENAI_INTER_BATCH_DELAY, OPENAI_MODEL
                enrich_and_classify_with_openai(
                    institutions,
                    province,
                    batch_size=OPENAI_BATCH_SIZE,
                    model_name=OPENAI_MODEL,
                    inter_batch_delay=OPENAI_INTER_BATCH_DELAY,
                )
            else:  # default: gemini
                from api.gemini import enrich_and_classify_with_gemini
                from config import GEMINI_BATCH_SIZE, GEMINI_INTER_BATCH_DELAY, GEMINI_MODEL
                # Use UI-selected model if provided, otherwise use config default
                model = gemini_model if gemini_model else GEMINI_MODEL
                logger.info("[LLM] Using Gemini model: %s", model)
                enrich_and_classify_with_gemini(
                    institutions,
                    province,
                    batch_size=GEMINI_BATCH_SIZE,
                    model_name=model,
                    inter_batch_delay=GEMINI_INTER_BATCH_DELAY,
                )
            logger.info("LLM enrichment complete (%.1fs)", time.time() - t0)
        except Exception as exc:  # noqa: BLE001
            logger.error("LLM pass failed after %.1fs: %s", time.time() - t0, exc)
        _cb("gemini", 1, 1)
        _state(institutions)
    else:
        logger.info("=== Stage 5b: LLM skipped ===")

    return institutions
