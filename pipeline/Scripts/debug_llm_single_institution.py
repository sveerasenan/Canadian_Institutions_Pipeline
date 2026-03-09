#!/usr/bin/env python3
"""
debug_llm_single_institution.py

Run and debug one institution end-to-end with explicit LLM API payload/response.

Default target:
  Pool's Cove Museum (Newfoundland and Labrador)

Examples:
  python debug_llm_single_institution.py
  python debug_llm_single_institution.py --provider openai
  python debug_llm_single_institution.py --minimal-website-text
  python debug_llm_single_institution.py --name "Pool's Cove Museum" --log-level DEBUG
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from api.overpass import fetch_institutions
from config import GEMINI_MODEL, OPENAI_MODEL, OUTPUT_DIR, PROVINCES
from processing.converter import convert_all
from processing.dedup import deduplicate
from processing.enrichment import enrich_all
from processing.subcategory import classify


def _configure_logging(level: str) -> None:
	logging.basicConfig(
		level=getattr(logging, level.upper()),
		format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
		datefmt="%H:%M:%S",
	)


def _slug(value: str) -> str:
	return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _norm(value: str) -> str:
	return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _snapshot(inst) -> dict[str, Any]:
	return {
		"name": inst.museum_name,
		"category": inst.category,
		"subcategory1": inst.subcategory1,
		"subcategory2": inst.subcategory2,
		"contact_first_name": inst.contact_first_name,
		"contact_last_name": inst.contact_last_name,
		"designation": inst.designation,
		"direct_email": inst.direct_email,
		"phone_number": inst.phone_number,
		"phone_extension": inst.phone_extension,
		"website_url": inst.website_url,
		"facebook_url": inst.facebook_url,
		"status": inst.status,
		"llm_enhanced": inst.llm_enhanced,
		"comments": inst.comments,
	}


def _print_title(label: str) -> None:
	print("\n" + "=" * 90)
	print(label)
	print("=" * 90)


def _find_target(institutions, target_name: str):
	target_norm = _norm(target_name)
	target_tokens = [t for t in target_norm.split() if len(t) > 2]

	exact = [i for i in institutions if _norm(i.museum_name) == target_norm]
	if exact:
		return exact[0], exact

	token_matches = []
	for inst in institutions:
		name_norm = _norm(inst.museum_name)
		if all(t in name_norm for t in target_tokens):
			token_matches.append(inst)
	if token_matches:
		token_matches.sort(key=lambda x: len(_norm(x.museum_name)))
		return token_matches[0], token_matches

	partial = [i for i in institutions if target_norm in _norm(i.museum_name)]
	if partial:
		return partial[0], partial

	return None, []


def _build_llm_batch(inst, province: str, input_mode: str = "full") -> list[dict]:
	if input_mode == "name-province-only":
		return [
			{
				"name": inst.museum_name,
				"province": province,
			}
		]

	return [
		{
			"name": inst.museum_name,
			"province": province,
			"existing_category": inst.category,
			"website_url": inst.website_url,
			"osm_tags": {k: v for k, v in inst.osm_tags.items() if not k.startswith("_")},
			"website_text": inst.website_text,
		}
	]


def _apply_llm_record(inst, rec: dict[str, Any]) -> None:
	changed = False

	def _fill(field: str, key: str) -> None:
		nonlocal changed
		value = str(rec.get(key) or "").strip()
		if value and not getattr(inst, field):
			setattr(inst, field, value)
			changed = True

	if rec.get("category"):
		inst.category = str(rec.get("category"))
		changed = True
	if rec.get("subcategory1"):
		inst.subcategory1 = str(rec.get("subcategory1"))
		changed = True
	if rec.get("subcategory2"):
		inst.subcategory2 = str(rec.get("subcategory2"))
		changed = True

	_fill("contact_first_name", "contact_first_name")
	_fill("contact_last_name", "contact_last_name")
	_fill("designation", "designation")
	_fill("direct_email", "direct_email")
	_fill("phone_number", "phone_number")
	_fill("phone_extension", "phone_extension")
	_fill("website_url", "website")
	_fill("facebook_url", "facebook_url")

	if changed:
		inst.llm_enhanced = "Yes"
		inst.website_available = "Yes" if inst.website_url else "No"
		has_contact = bool(inst.contact_first_name or inst.contact_last_name)
		has_email = bool(inst.direct_email)
		has_facebook = bool(inst.facebook_url)
		if has_contact and has_email:
			inst.status = "Gold"
		elif has_facebook:
			inst.status = "Silver"
		else:
			inst.status = "Bronze"


def main() -> int:
	parser = argparse.ArgumentParser(description="Debug one institution against LLM API")
	parser.add_argument("--name", default="Pool's Cove Museum")
	parser.add_argument("--province", default="Newfoundland and Labrador", choices=PROVINCES)
	parser.add_argument("--provider", default="gemini", choices=["gemini", "openai"])
	parser.add_argument("--model", default=None, help="Override model name")
	parser.add_argument(
		"--input-mode",
		default="name-province-only",
		choices=["full", "name-province-only"],
		help="LLM input payload mode for this debug run.",
	)
	parser.add_argument("--minimal-website-text", action="store_true")
	parser.add_argument("--skip-enrichment", action="store_true")
	parser.add_argument(
		"--disable-playwright",
		dest="disable_playwright",
		action="store_true",
		default=True,
		help="Disable Playwright rendering (default: True for debugger runs).",
	)
	parser.add_argument(
		"--enable-playwright",
		dest="disable_playwright",
		action="store_false",
		help="Enable Playwright rendering for this run.",
	)
	parser.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
	args = parser.parse_args()

	_configure_logging(args.log_level)
	logger = logging.getLogger("debug_llm_single")

	_print_title("STEP 1: Fetch Museums from Overpass")
	raw = fetch_institutions(args.province, categories=["Museums"], use_cache=True, test_mode=False)
	institutions = deduplicate(convert_all(raw))
	logger.info("Loaded %d museum records after dedup", len(institutions))

	target, candidates = _find_target(institutions, args.name)
	if not target:
		print(f"Target not found: {args.name}")
		print("Closest candidates:")
		for inst in institutions[:15]:
			print(f"  - {inst.museum_name}")
		return 1

	if len(candidates) > 1:
		print("Multiple candidate matches found; using:", target.museum_name)
		for inst in candidates[:10]:
			print(f"  - {inst.museum_name}")

	_print_title("STEP 2: Initial Institution")
	classify(target)
	print(json.dumps(_snapshot(target), indent=2, ensure_ascii=False))

	if not args.skip_enrichment:
		_print_title("STEP 3: Website Enrichment")
		enrich_all(
			[target],
			province=args.province,
			disable_playwright=args.disable_playwright,
			skip_manitoba_travel_scan=False,
		)
		print(json.dumps(_snapshot(target), indent=2, ensure_ascii=False))
	else:
		_print_title("STEP 3: Website Enrichment Skipped")

	if args.minimal_website_text:
		target.website_text = f"Institution: {target.museum_name}\nProvince: {args.province}"

	batch_input = _build_llm_batch(target, args.province, input_mode=args.input_mode)
	_print_title(f"STEP 4: Payload sent to LLM ({args.input_mode})")
	print(json.dumps(batch_input, indent=2, ensure_ascii=False))
	ts = datetime.now().strftime("%Y%m%d_%H%M%S")
	safe_name = _slug(target.museum_name) or "institution"
	out_prefix = OUTPUT_DIR / f"llm_debug_{safe_name}_{ts}"

	model = args.model
	if args.provider == "gemini":
		from api.gemini import _build_combined_prompt, _call_gemini

		model = model or GEMINI_MODEL
		prompt = _build_combined_prompt(batch_input)
		response = _call_gemini(prompt, model)
	else:
		from api.openai_llm import _build_combined_prompt, _call_openai

		model = model or OPENAI_MODEL
		prompt = _build_combined_prompt(batch_input)
		response = _call_openai(prompt, model)

	prompt_path = out_prefix.with_suffix(".prompt.txt")
	response_path = out_prefix.with_suffix(".response.json")
	prompt_path.write_text(prompt, encoding="utf-8")
	response_path.write_text(json.dumps(response, ensure_ascii=False, indent=2), encoding="utf-8")

	_print_title(f"STEP 5: LLM API response ({args.provider}:{model})")
	print(json.dumps(response, indent=2, ensure_ascii=False))
	print(f"\nSaved prompt: {prompt_path}")
	print(f"Saved response: {response_path}")

	rec = None
	name_key = _norm(target.museum_name)
	for item in response if isinstance(response, list) else []:
		if _norm(str(item.get("name", ""))) == name_key:
			rec = item
			break
	if rec is None and isinstance(response, list) and response:
		rec = response[0]

	if not rec:
		_print_title("STEP 6: No matching LLM record returned")
		print("No update applied.")
		return 0

	before = _snapshot(target)
	_apply_llm_record(target, rec)
	after = _snapshot(target)

	_print_title("STEP 6: Before vs After LLM Apply")
	print("BEFORE")
	print(json.dumps(before, indent=2, ensure_ascii=False))
	print("\nAFTER")
	print(json.dumps(after, indent=2, ensure_ascii=False))

	if before["status"] == after["status"]:
		print("\nStatus unchanged.")
	else:
		print(f"\nStatus changed: {before['status']} -> {after['status']}")

	return 0


if __name__ == "__main__":
	sys.exit(main())

