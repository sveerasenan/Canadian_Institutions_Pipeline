"""
ui/app.py – Streamlit front-end for the Canadian Institutions Pipeline.

Launch with:
    streamlit run ui/app.py
  OR via the project root alias:
    streamlit run main.py --  (sets STREAMLIT_MODE env var)
"""
from __future__ import annotations

import logging
import sys
from datetime import datetime
from pathlib import Path

# Make sure the project root is on sys.path when launched from ui/
_root = str(Path(__file__).parent.parent)
if _root not in sys.path:
    sys.path.insert(0, _root)

import streamlit as st

from api.cache import cache_stats, clear_cache
from config import CATEGORIES, OUTPUT_DIR, PROVINCES
from pipeline import run_pipeline
from processing.output import institutions_to_df, save_csv, to_csv_bytes

logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(name)s  %(message)s")
logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Page config
# ─────────────────────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Canadian Institutions Pipeline",
    page_icon="🏛️",
    layout="wide",
)


# ─────────────────────────────────────────────────────────────────────────────
# Sidebar – Controls
# ─────────────────────────────────────────────────────────────────────────────

with st.sidebar:
    st.title("🏛️ Canadian Institutions")
    st.markdown("---")

    province = st.selectbox(
        "Province / Territory",
        options=PROVINCES,
        index=PROVINCES.index("Ontario"),
        help="Select the Canadian province or territory to query.",
    )

    categories = st.multiselect(
        "Categories",
        options=CATEGORIES,
        default=CATEGORIES,
        help="Select one or more institution categories. Defaults to all.",
    )

    st.markdown("---")
    st.subheader("Data Source")
    
    api_source = st.radio(
        "API Source",
        options=["OpenStreetMap (Overpass)", "Google Places API"],
        index=0,
        help=(
            "**OpenStreetMap (Overpass)**: Free, no API key required, "
            "excellent coverage for museums and cultural sites.\n\n"
            "**Google Places API**: Requires API key, rich contact data, "
            "better for Hospitality, Commerce, and Tour Operators."
        ),
    )
    
    use_google_places = api_source == "Google Places API"

    st.markdown("---")
    st.subheader("Options")

    use_cache = st.toggle(
        "Use cached API responses",
        value=True,
        help="Cached results expire after 24 hours.",
    )

    skip_enrichment = st.toggle(
        "Skip website enrichment",
        value=False,
        help=(
            "Skip crawling institution websites. "
            "Results will have fewer contact details but run much faster."
        ),
    )

    skip_manitoba_travel_scan = st.toggle(
        "Skip Additional URL Enrichment",
        value=False,
        help=(
            "For Manitoba runs, skip supplemental Travel Manitoba URL probing "
            "to reduce 404 requests and speed up enrichment."
        ),
    )

    disable_playwright = st.toggle(
        "Disable JavaScript rendering (Playwright)",
        value=True,
        help=(
            "Disable Playwright browser for JavaScript-rendered pages. "
            "Recommended when using Python 3.13 on Windows due to compatibility issues. "
            "Most websites work fine without JavaScript rendering."
        ),
    )

    use_wikipedia = st.toggle(
        "Supplement with Wikipedia",
        value=True,
        help=(
            "Add museums from Wikipedia's 'List of museums in Canada'. "
            "Fills gaps in OSM coverage, especially for smaller provinces."
        ),
    )

    st.markdown("---")
    st.subheader("Gemini AI Enrichment")
    st.caption(
        "Uses an LLM to classify subcategories and extract contact "
        "details from scraped website text in a single API call per batch. "
        "Requires an API key in `secrets.toml`."
    )

    use_gemini = st.toggle(
        "Enable LLM enrichment",
        value=False,
        help="One combined LLM pass: classifies categories and extracts contacts.",
    )

    detailed_website_text = st.toggle(
        "Use detailed website_text",
        value=False,
        help=(
            "When enabled, send detailed scraped website context to the LLM. "
            "When disabled, send only institution name and province."
        ),
    )

    llm_provider = "gemini"
    gemini_model = "gemini-3-pro-preview"  # default
    if use_gemini:
        llm_provider = st.radio(
            "LLM provider",
            options=["Gemini (Google)", "OpenAI (GPT-4o mini)"],
            index=0,
            horizontal=True,
            help="Gemini is free-tier; OpenAI requires a paid API key.",
        )
        llm_provider = "openai" if "OpenAI" in llm_provider else "gemini"
        
        if llm_provider == "gemini":
            gemini_model = st.selectbox(
                "Gemini model",
                options=[
                    "gemini-3-pro-preview",
                    "gemini-2.5-flash",
                    "gemini-2.5-pro",
                    "gemini-3-flash-preview",
                ],
                index=0,
                help=(
                    "Gemini 3 Pro: Best quality, slower. "
                    "Gemini 2.5 Flash: Fast, good quality. "
                    "Gemini 2.5 Pro: Balanced. "
                    "Gemini 3 Flash: Fast with newer model."
                ),
            )

    st.markdown("---")
    st.subheader("Testing")
    test_mode = st.toggle(
        "Test mode (first 30 records only)",
        value=False,
        help=(
            "Cap results at 30 institutions after dedup. "
            "Useful for quick LLM tests to minimise API usage and wait time."
        ),
    )

    st.markdown("---")
    run_btn = st.button("▶ Run Pipeline", type="primary", width='stretch')

    st.markdown("---")
    st.subheader("Cache Management")
    stats = cache_stats()
    st.caption(
        f"Entries: {stats['total_entries']}  \n"
        f"Oldest: {stats['oldest'] or 'N/A'}  \n"
        f"Newest: {stats['newest'] or 'N/A'}"
    )
    if st.button("🗑️ Clear Cache", width='stretch'):
        deleted = clear_cache()
        st.success(f"Cleared {deleted} cache entries.")


# ─────────────────────────────────────────────────────────────────────────────
# Main area
# ─────────────────────────────────────────────────────────────────────────────

st.title("Canadian Cultural Institutions Pipeline")
st.markdown(
    "Fetches museums, art galleries, zoos, aquariums, botanical gardens, "
    "archives, heritage sites, hospitality, commerce, and tour operators from "
    "**OpenStreetMap (Overpass API)** or **Google Places API**, "
    "then enriches and exports them as CSV."
)

if not run_btn:
    st.info("Configure options in the sidebar and click **▶ Run Pipeline** to begin.")
    st.stop()

if not categories:
    st.error("Please select at least one category.")
    st.stop()

# ── Progress display ──────────────────────────────────────────────────────────

progress_bar = st.progress(0, text="Initialising…")
status_text = st.empty()
institutions_state: list = []

def _update_progress(stage: str, cur: int, tot: int) -> None:
    if stage == "fetch":
        api_name = "Google Places API" if use_google_places else "Overpass API"
        progress_bar.progress(5, text=f"Fetching from {api_name}…")
    elif stage == "wikipedia":
        progress_bar.progress(15, text="Fetching Wikipedia museum list…")
    elif stage == "enrich":
        pct = int(20 + 55 * (cur / max(tot, 1)))
        progress_bar.progress(pct, text=f"Enriching websites… {cur}/{tot}")
    elif stage == "gemini":
        progress_bar.progress(90, text="Gemini: classifying + extracting contacts…")


with st.spinner("Running pipeline – this may take a few minutes…"):
    try:
        institutions = run_pipeline(
            province=province,
            categories=categories,
            use_cache=use_cache,
            skip_enrichment=skip_enrichment,
            disable_playwright=disable_playwright,
            use_wikipedia=use_wikipedia,
            use_gemini=use_gemini,
            llm_provider=llm_provider,
            gemini_model=gemini_model if llm_provider == "gemini" else None,
            test_mode=test_mode,
            detailed_website_text=detailed_website_text,
            use_google_places=use_google_places,
            skip_manitoba_travel_scan=skip_manitoba_travel_scan,
            progress_callback=_update_progress,
        )
        progress_bar.progress(100, text="Complete ✓")

        # Auto-save to output/ directory with timestamp
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_province = province.replace(" ", "_")
        _out_path = save_csv(
            institutions,
            OUTPUT_DIR / f"{safe_province}_{ts}.csv",
        )
        logger.info("Auto-saved results to %s", _out_path)
    except Exception as exc:
        progress_bar.empty()
        st.error(f"Pipeline failed: {exc}")
        logger.exception("Pipeline error")
        st.stop()

# ─────────────────────────────────────────────────────────────────────────────
# Results
# ─────────────────────────────────────────────────────────────────────────────

if not institutions:
    st.warning("No institutions found. Try a different province or category.")
    st.stop()

st.success(f"Saved to `output/{_out_path.name}`")

df = institutions_to_df(institutions)

# ── Summary metrics ───────────────────────────────────────────────────────────

col1, col2, col3, col4 = st.columns(4)
col1.metric("Total Institutions", len(df))
col2.metric("🥇 Gold", int((df["status"] == "Gold").sum()))
col3.metric("🥈 Silver", int((df["status"] == "Silver").sum()))
col4.metric("🥉 Bronze", int((df["status"] == "Bronze").sum()))

# ── Category breakdown ────────────────────────────────────────────────────────

with st.expander("📊 Category Breakdown", expanded=False):
    st.bar_chart(df["category"].value_counts())

# ── Data table ────────────────────────────────────────────────────────────────

st.subheader(f"Results — {province}")

# Filter controls
with st.expander("🔍 Filter Results", expanded=False):
    f_status = st.multiselect(
        "Status",
        options=["Gold", "Silver", "Bronze"],
        default=["Gold", "Silver", "Bronze"],
    )
    f_category = st.multiselect(
        "Category",
        options=df["category"].unique().tolist(),
        default=df["category"].unique().tolist(),
    )
    f_website = st.selectbox(
        "Website available",
        options=["All", "Yes", "No"],
        index=0,
    )

filtered_df = df[
    df["status"].isin(f_status) & df["category"].isin(f_category)
]
if f_website != "All":
    filtered_df = filtered_df[filtered_df["website_available"] == f_website]

st.dataframe(
    filtered_df,
    width='stretch',
    height=500,
    column_config={
        "full url of Website with http": st.column_config.LinkColumn("Website"),
        "facebook_url": st.column_config.LinkColumn("Facebook"),
        "status": st.column_config.TextColumn("Status"),
    },
)

# ── Download button ───────────────────────────────────────────────────────────

csv_bytes = to_csv_bytes(institutions)
st.download_button(
    label="⬇️ Download Full CSV",
    data=csv_bytes,
    file_name=f"canadian_institutions_{province.replace(' ', '_')}_{ts}.csv",
    mime="text/csv",
    type="primary",
)

filtered_csv_bytes = to_csv_bytes(
    [inst for inst in institutions
     if inst.status in f_status
     and inst.category in f_category
     and (f_website == "All" or inst.website_available == f_website)]
)
st.download_button(
    label="⬇️ Download Filtered CSV",
    data=filtered_csv_bytes,
    file_name=f"canadian_institutions_{province.replace(' ', '_')}_{ts}_filtered.csv",
    mime="text/csv",
)

st.caption(
    "Data source: © OpenStreetMap contributors (ODbL).  "
    "Contact enrichment from publicly available institution websites."
)
