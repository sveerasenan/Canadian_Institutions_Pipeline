#!/usr/bin/env python3
"""
main.py – Dual-mode entry point.

CLI usage:
    python main.py --province Ontario
    python main.py --province "British Columbia" --categories Museums "Art Galleries"
    python main.py --province Ontario --use-google-places
    python main.py --province Ontario --no-cache --skip-enrichment --output out.csv

Streamlit UI usage:
    streamlit run main.py
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

# ─────────────────────────────────────────────────────────────────────────────
# Detect Streamlit mode before importing heavy UI deps
# ─────────────────────────────────────────────────────────────────────────────
_STREAMLIT_MODE = (
    "streamlit" in sys.modules
    or os.environ.get("STREAMLIT_MODE", "") == "1"
    or any("streamlit" in arg for arg in sys.argv)
)

if _STREAMLIT_MODE:
    # Forward to Streamlit app
    from ui.app import *  # noqa: F401,F403 – Streamlit discovers the script
else:
    # ── CLI ───────────────────────────────────────────────────────────────────
    from config import CATEGORIES, OUTPUT_DIR, PROVINCES
    from pipeline import run_pipeline
    from processing.output import save_csv

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt="%H:%M:%S",
    )
    logger = logging.getLogger("main")

    def _parse_args() -> argparse.Namespace:
        parser = argparse.ArgumentParser(
            description="Canadian Institutions Pipeline – CLI",
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog="""
Examples:
  python main.py --province Ontario
  python main.py --province "British Columbia" --categories Museums "Art Galleries"
  python main.py --province Ontario --use-google-places
  python main.py --province Ontario --no-cache --skip-enrichment --output out.csv
  python main.py --list-provinces
  python main.py --list-categories
            """,
        )
        parser.add_argument(
            "--province",
            metavar="PROVINCE",
            help="Canadian province or territory (required unless --list-* flag used).",
        )
        parser.add_argument(
            "--categories",
            nargs="+",
            metavar="CATEGORY",
            help=(
                "One or more categories. "
                f"Defaults to all: {CATEGORIES}. "
                "Use quotes for multi-word names."
            ),
        )
        parser.add_argument(
            "--output",
            metavar="FILE",
            default=None,
            help="Output CSV file path. Defaults to output/<province>_<timestamp>.csv",
        )
        parser.add_argument(
            "--no-cache",
            action="store_true",
            help="Bypass the local cache and always fetch from the selected API source.",
        )
        parser.add_argument(
            "--no-wikipedia",
            action="store_true",
            help="Skip supplementing results with the Wikipedia museum list.",
        )
        parser.add_argument(
            "--skip-enrichment",
            action="store_true",
            help="Skip website crawling enrichment stage.",
        )
        parser.add_argument(
            "--skip-manitoba-travel-scan",
            "--skip-additional-url-enrichment",
            action="store_true",
            dest="skip_manitoba_travel_scan",
            help=(
                "Skip additional URL enrichment scans (Manitoba Travel Manitoba/Wikidata) "
                "to reduce 404 checks and speed up Manitoba enrichment."
            ),
        )
        parser.add_argument(
            "--disable-playwright",
            action="store_true",
            help="Disable JavaScript rendering (Playwright) during enrichment.",
        )
        parser.add_argument(
            "--use-google-places",
            action="store_true",
            help=(
                "Use Google Places API instead of OpenStreetMap/Overpass "
                "(requires api_key in secrets.toml under [google_places])."
            ),
        )
        parser.add_argument(
            "--use-gemini",
            action="store_true",
            help=(
                "Enable LLM combined classify+enrich pass (requires "
                "gemini_api_key or openai_api_key in secrets.toml)."
            ),
        )
        parser.add_argument(
            "--llm-provider",
            default="gemini",
            choices=["gemini", "openai"],
            help="LLM provider to use when --use-gemini is set (default: gemini).",
        )
        parser.add_argument(
            "--test-mode",
            action="store_true",
            help="Cap institutions at first 30 records after dedup (for quick LLM tests).",
        )
        parser.add_argument(
            "--minimal-website-text",
            dest="minimal_website_text",
            action="store_true",
            default=True,
            help=(
                "Use minimal website_text for LLM (institution name + province only) "
                "instead of detailed scraped text."
            ),
        )
        parser.add_argument(
            "--detailed-website-text",
            dest="minimal_website_text",
            action="store_false",
            help="Use detailed scraped website_text for LLM instead of minimal mode.",
        )
        parser.add_argument(
            "--list-provinces",
            action="store_true",
            help="Print all supported provinces/territories and exit.",
        )
        parser.add_argument(
            "--list-categories",
            action="store_true",
            help="Print all supported categories and exit.",
        )
        parser.add_argument(
            "--log-level",
            default="INFO",
            choices=["DEBUG", "INFO", "WARNING", "ERROR"],
            help="Logging verbosity (default: INFO).",
        )
        return parser.parse_args()

    def _progress(stage: str, cur: int, tot: int) -> None:
        if stage == "enrich" and tot > 0:
            pct = int(100 * cur / tot)
            print(f"\r  Enriching websites… {cur}/{tot} ({pct}%)", end="", flush=True)
            if cur == tot:
                print()

    def main() -> int:
        args = _parse_args()

        # Adjust log level
        logging.getLogger().setLevel(getattr(logging, args.log_level))

        if args.list_provinces:
            print("Supported provinces / territories:")
            for p in PROVINCES:
                print(f"  {p}")
            return 0

        if args.list_categories:
            print("Supported categories:")
            for c in CATEGORIES:
                print(f"  {c}")
            return 0

        if not args.province:
            print("ERROR: --province is required. Use --list-provinces to see options.")
            return 1

        province = args.province
        if province not in PROVINCES:
            # Case-insensitive fuzzy match
            matches = [p for p in PROVINCES if p.lower() == province.lower()]
            if matches:
                province = matches[0]
            else:
                print(
                    f"ERROR: Unknown province '{province}'. "
                    "Use --list-provinces to see valid options."
                )
                return 1

        categories = args.categories or None
        if categories:
            unknown = [c for c in categories if c not in CATEGORIES]
            if unknown:
                print(
                    f"ERROR: Unknown categories: {unknown}. "
                    "Use --list-categories to see valid options."
                )
                return 1

        # Choose output path
        if args.output:
            output_path = Path(args.output)
        else:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            safe_province = province.replace(" ", "_")
            output_path = OUTPUT_DIR / f"{safe_province}_{ts}.csv"

        print(f"Province  : {province}")
        print(f"Categories: {categories or 'ALL'}")
        print(f"Data Source: {'Google Places API' if args.use_google_places else 'OpenStreetMap (Overpass)'}")
        print(f"Cache     : {'disabled' if args.no_cache else 'enabled'}")
        print(f"Wikipedia : {'disabled' if args.no_wikipedia else 'enabled'}")
        print(f"Enrichment: {'skipped' if args.skip_enrichment else 'enabled'}")
        print(f"Playwright: {'disabled' if args.disable_playwright else 'enabled'}")
        print(f"Addl URL  : {'skipped' if args.skip_manitoba_travel_scan else 'enabled'}")
        print(f"LLM       : {'enabled (' + args.llm_provider + ')' if args.use_gemini else 'disabled'}")
        print(f"WebText   : {'minimal' if args.minimal_website_text else 'detailed'}")
        print(f"Test mode : {'on (first 30)' if args.test_mode else 'off'}")
        print(f"Output    : {output_path}")
        print()

        latest_institutions = []

        def _capture_state(insts):
            nonlocal latest_institutions
            latest_institutions = insts

        def _save_incomplete(suffix: str = "-incomplete") -> Path | None:
            if not latest_institutions:
                return None
            incomplete_path = output_path.with_name(f"{output_path.stem}{suffix}{output_path.suffix}")
            return save_csv(latest_institutions, incomplete_path)

        try:
            institutions = run_pipeline(
                province=province,
                categories=categories,
                use_cache=not args.no_cache,
                skip_enrichment=args.skip_enrichment,
                disable_playwright=args.disable_playwright,
                use_wikipedia=not args.no_wikipedia,
                use_gemini=args.use_gemini,
                llm_provider=args.llm_provider,
                test_mode=args.test_mode,
                detailed_website_text=not args.minimal_website_text,
                use_google_places=args.use_google_places,
                skip_manitoba_travel_scan=args.skip_manitoba_travel_scan,
                progress_callback=_progress,
                state_callback=_capture_state,
            )
        except KeyboardInterrupt:
            partial_path = _save_incomplete()
            if partial_path:
                print(f"\nInterrupted by user. Saved incomplete output to: {partial_path}")
            else:
                print("\nInterrupted by user.")
            return 130
        except Exception as exc:
            partial_path = _save_incomplete()
            if partial_path:
                logger.error("Pipeline failed. Saved incomplete output to: %s", partial_path)
            logger.exception("Pipeline failed: %s", exc)
            return 1

        # Save results
        saved_path = save_csv(institutions, output_path)

        print(f"\nDone: {len(institutions)} institutions saved to: {saved_path}")

        # Summary table
        from collections import Counter
        status_counts = Counter(i.status for i in institutions)
        print(
            f"  Gold: {status_counts['Gold']}  "
            f"Silver: {status_counts['Silver']}  "
            f"Bronze: {status_counts['Bronze']}"
        )
        return 0

    if __name__ == "__main__":
        sys.exit(main())
