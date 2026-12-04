from __future__ import annotations

import re
import hashlib
import os
from io import BytesIO
from urllib.parse import parse_qs, urlparse

import pandas as pd
import plotly.express as px
import streamlit as st

from review_intel import database as db
from review_intel.anomalies import find_anomaly_signals
from review_intel.comparison import (
    build_google_business_company_summary,
    build_company_summary,
    build_keyword_comparison_rows,
    parse_comparison_entries,
    parse_google_business_comparison_entries,
)
from review_intel.keywords import (
    LANGUAGE_LABELS,
    count_curated_keywords,
    detect_review_language,
    search_reviews_by_keyword,
)
from review_intel.play_store import (
    ReviewCollectionError as PlayStoreCollectionError,
    fetch_app_metrics as fetch_play_store_metrics,
    fetch_reviews as fetch_play_store_reviews,
    normalize_reviews,
)
from review_intel.google_business import (
    GoogleBusinessScraperClient,
    GoogleBusinessScraperError,
    validate_google_maps_url,
)
from review_intel.sentiment import MODEL_NAME, SentimentModelError, classify_texts
from review_intel.themes import THEME_LIBRARY, analyze_review_themes


COUNTRY_CODE = "in"
LANGUAGE_OPTIONS = {
    "English": "en",
    "Hindi": "hi",
}
PLAY_STORE_COUNTRIES = {"in": "India", "us": "United States", "gb": "United Kingdom"}
PLAY_STORE_FEEDS = {
    "English (India)": ("in", "en"),
    "English (United States)": ("us", "en"),
    "English (United Kingdom)": ("gb", "en"),
    "Hindi (India)": ("in", "hi"),
}
CHANNEL_OPTIONS = {
    "Google Play": "google_play",
    "Google Business Profile": "google_business",
    "Justdial": "justdial",
}
st.set_page_config(
    page_title="Review Intelligence",
    page_icon="📊",
    layout="wide",
)


@st.cache_resource
def initialize_database_once(schema_revision: int) -> None:
    db.initialize_database()


try:
    initialize_database_once(schema_revision=1)
except db.DatabaseConfigurationError as exc:
    st.error(str(exc))
    st.info(
        "To keep using the app on this computer, set REVIEW_DB_BACKEND=sqlite in your .env file. "
        "To use Supabase, add the database connection string from your Supabase project's Connect panel."
    )
    st.stop()
except Exception as exc:
    st.error(f"The {db.get_backend_name()} database could not be initialized: {exc}")
    st.info("Check your database settings and internet connection, then restart the app.")
    st.stop()


def parse_play_store_app_id(value: str) -> tuple[str | None, str]:
    raw = value.strip()
    if not raw:
        return None, "Paste a Google Play listing URL or package ID."

    if "://" not in raw and re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+", raw):
        return raw, ""

    try:
        parsed = urlparse(raw)
    except ValueError:
        return None, "That does not look like a valid URL."

    host = (parsed.hostname or "").lower()
    if host not in {"play.google.com", "www.play.google.com"}:
        return None, "Use a Google Play URL such as play.google.com/store/apps/details?id=..."
    if not parsed.path.startswith("/store/apps/details"):
        return None, "Use a Google Play app listing URL, not a search or developer page."
    app_id = parse_qs(parsed.query).get("id", [None])[0]
    if not app_id or not re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+", app_id):
        return None, "I could not find a valid package ID in the URL's `id` parameter."
    return app_id, ""


def language_label(code: str) -> str:
    return next((label for label, value in LANGUAGE_OPTIONS.items() if value == code), code)


def play_feed_label(country: str, language: str) -> str:
    country_label = PLAY_STORE_COUNTRIES.get(country.lower(), country.upper())
    return f"{language_label(language)} ({country_label})"


def review_feed_pairs(review: dict | pd.Series) -> list[tuple[str, str]]:
    """Return every selected Play Store feed in which this review was found."""
    raw_feeds = review.get("source_feeds")
    pairs: list[tuple[str, str]] = []
    if isinstance(raw_feeds, str):
        for item in raw_feeds.split(","):
            country, separator, language = item.partition("|")
            if separator and country and language:
                pairs.append((country.lower(), language.lower()))
    if pairs:
        return pairs
    return [(str(review.get("country", COUNTRY_CODE)), str(review.get("source_language", "auto")))]


def review_feed_names(review: dict | pd.Series) -> str:
    if review.get("device") != "android":
        return str(review.get("source_language") or "")
    return ", ".join(
        play_feed_label(country, language)
        for country, language in review_feed_pairs(review)
    )


def render_download_button(frame: pd.DataFrame, app_id: str) -> None:
    content = frame.to_csv(index=False).encode("utf-8-sig")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", app_id).strip("._") or "reviews"
    st.download_button(
        "Download collected reviews as CSV",
        data=content,
        file_name=f"{safe_name}-reviews.csv",
        mime="text/csv",
    )


def clear_selected_source() -> None:
    st.session_state["app_id"] = ""
    st.session_state["app_url"] = ""
    st.session_state["source_mode"] = ""
    st.session_state["pending_csv_reviews"] = []
    st.session_state.pop("review_count_limit_v2", None)


def ensure_play_store_sources(
    app_id: str,
    app_url: str,
    source_specs: list[tuple[str, str]],
) -> list[dict]:
    for country, language in source_specs:
        db.upsert_source(
            app_id=app_id,
            app_url=app_url,
            country=country,
            language=language,
            device="android",
        )
    return [
        source
        for source in db.get_sources(app_id)
        if (source["country"], source["language"]) in source_specs
        and source["device"] == "android"
    ]


def ensure_google_business_source(app_id: str, app_url: str) -> list[dict]:
    db.upsert_source(
        app_id=app_id,
        app_url=app_url,
        country="in",
        language="auto",
        device="google_business",
    )
    return [
        source for source in db.get_sources(app_id)
        if source["device"] == "google_business"
    ]


def fetch_and_analyze_google_business(app_id: str, app_url: str, review_limit: int) -> dict:
    source = ensure_google_business_source(app_id, app_url)[0]
    started_at = db.utc_now()
    try:
        client = GoogleBusinessScraperClient()
        with st.status("Starting Google Business Profile review collection…", expanded=False) as progress:
            reviews, metadata = client.fetch_reviews(
                app_url,
                review_limit,
                on_progress=lambda message: progress.update(label=message, state="running"),
            )
            progress.update(label=f"Received {len(reviews):,} written reviews", state="complete")
        db.upsert_reviews(source["source_key"], reviews)
        db.mark_source_synced(source["source_key"])
        db.record_refresh(
            source["source_key"], started_at, len(reviews), None,
            "success" if reviews else "empty",
            str(metadata.get("warning") or ""),
        )
        analysis_error = analyze_saved_reviews(app_id)
        return {
            "app_id": app_id,
            "outcomes": [{"feed": "Google Business Profile", "count": len(reviews), "status": "success", "detail": ""}],
            "metadata_error": "",
            "analysis_error": analysis_error,
            "warning": metadata.get("warning") or "",
        }
    except GoogleBusinessScraperError as exc:
        db.record_refresh(source["source_key"], started_at, 0, None, "failed", str(exc))
        return {
            "app_id": app_id,
            "outcomes": [{"feed": "Google Business Profile", "count": 0, "status": "failed", "detail": str(exc)}],
            "metadata_error": "",
            "analysis_error": "",
            "warning": "",
        }


def analyze_saved_reviews(app_id: str) -> str:
    unanalyzed_rows = [
        row for row in db.get_reviews(app_id)
        if row.get("review_text") and not row.get("sentiment")
    ]
    if not unanalyzed_rows:
        return ""
    try:
        with st.spinner(f"Analyzing {len(unanalyzed_rows):,} saved reviews locally…"):
            analysis = classify_texts([row["review_text"] for row in unanalyzed_rows])
            for row, result in zip(unanalyzed_rows, analysis):
                db.save_sentiment(
                    row["source_key"],
                    row["review_id"],
                    result["sentiment"],
                    result["score"],
                    MODEL_NAME,
                )
    except SentimentModelError as exc:
        return str(exc)
    return ""


def fetch_and_analyze_play_store_app(
    app_id: str,
    app_url: str,
    review_limit: int,
) -> dict:
    source_specs = list(PLAY_STORE_FEEDS.values())
    selected_sources = ensure_play_store_sources(app_id, app_url, source_specs)
    outcomes: list[dict[str, str | int]] = []
    metadata_error = ""

    with st.spinner(f"Fetching Play Store data for {app_id}…"):
        try:
            metrics = fetch_play_store_metrics(app_id, country="in", language="en")
            db.save_play_store_metrics(app_id, metrics)
        except PlayStoreCollectionError as exc:
            metadata_error = str(exc)

        for source in selected_sources:
            feed_name = play_feed_label(source["country"], source["language"])
            started_at = db.utc_now()
            try:
                reviews = fetch_play_store_reviews(
                    app_id=app_id,
                    country=source["country"],
                    language=source["language"],
                    limit=int(review_limit),
                )
                db.upsert_reviews(source["source_key"], reviews)
                db.mark_source_synced(source["source_key"])
                db.record_refresh(
                    source["source_key"],
                    started_at,
                    len(reviews),
                    None,
                    "success" if reviews else "empty",
                )
                outcomes.append(
                    {"feed": feed_name, "count": len(reviews), "status": "success", "detail": ""}
                )
            except PlayStoreCollectionError as exc:
                db.record_refresh(source["source_key"], started_at, 0, None, "failed", str(exc))
                outcomes.append(
                    {"feed": feed_name, "count": 0, "status": "failed", "detail": str(exc)}
                )

    analysis_error = analyze_saved_reviews(app_id)
    return {
        "app_id": app_id,
        "outcomes": outcomes,
        "metadata_error": metadata_error,
        "analysis_error": analysis_error,
    }


with st.sidebar:
    st.header("Review data storage")
    st.caption("Sentiment and keyword analysis run on this computer.")
    st.caption(f"Database: {db.get_backend_name()}")

st.title("Review Intelligence")
st.write("Choose a channel, provide its listing URL or a CSV file, then fetch and analyze reviews.")

if "review_ui_version" not in st.session_state:
    st.session_state["review_ui_version"] = 2
    st.session_state["app_id"] = ""
    st.session_state["app_url"] = ""
    st.session_state["source_mode"] = ""
    st.session_state["pending_csv_reviews"] = []
    st.session_state["active_channel"] = "Google Play"
if "channel_choice_v2" not in st.session_state or st.session_state["channel_choice_v2"] not in CHANNEL_OPTIONS:
    st.session_state["channel_choice_v2"] = "Google Play"
if "source_url_input_v2" not in st.session_state:
    st.session_state["source_url_input_v2"] = ""
if "comparison_active_v1" not in st.session_state:
    st.session_state["comparison_active_v1"] = False
    st.session_state["comparison_items_v1"] = []
    st.session_state["comparison_results_v1"] = []
    st.session_state["comparison_channel_v1"] = ""

channel_label = st.selectbox(
    "1. Choose a review channel",
    options=list(CHANNEL_OPTIONS),
    key="channel_choice_v2",
)
channel = CHANNEL_OPTIONS[channel_label]
if channel_label != st.session_state.get("active_channel"):
    st.session_state["active_channel"] = channel_label
    clear_selected_source()
    st.session_state["source_url_input_v2"] = ""
    st.session_state.pop("source_csv_upload_v2", None)
    st.session_state.pop("review_count_limit_v2", None)
    st.session_state["comparison_active_v1"] = False
    st.session_state["comparison_items_v1"] = []
    st.session_state["comparison_channel_v1"] = ""

is_play_store = channel == "google_play"
is_google_business = channel == "google_business"
is_supported_channel = is_play_store or is_google_business
if is_play_store:
    st.caption(
        "Google Play collection is automatic: English reviews from India, the US, and UK, plus Hindi reviews from India. "
        "Hinglish has no separate feed; mixed-script and known Romanized Hindi wording is grouped as Hinglish in the dashboard."
    )
    st.warning(
        "Google Play collection uses an unofficial community scraper and an undocumented endpoint. "
        "It may be blocked or stop working, and collection may conflict with Google's instructions."
    )
elif is_google_business:
    st.caption(
        "Paste a Google Maps business listing URL. The configured scraper service collects reviews, "
        "then this app stores them in its own database and runs local sentiment and keyword analysis."
    )
    if not os.getenv("GOOGLE_BUSINESS_API_URL"):
        st.warning("Google Business fetching needs GOOGLE_BUSINESS_API_URL configured for the scraper API service.")
else:
    st.info(
        f"{channel_label} is a placeholder for now. URL fetching, CSV import, and analysis for this channel "
        "are not enabled yet."
    )

if is_play_store:
    with st.expander("Compare multiple companies", expanded=False):
        st.caption(
            "Enter two or more Play Store app URLs, one per line. Optionally add a company label before a vertical bar. "
            "For example: Broomees | https://play.google.com/store/apps/details?id=app.example"
        )
        with st.form("compare-play-store-form-v1"):
            comparison_urls = st.text_area(
                "Play Store URLs to compare",
                key="comparison_urls_input_v1",
                placeholder=(
                    "Company A | https://play.google.com/store/apps/details?id=com.company.a\n"
                    "Company B | https://play.google.com/store/apps/details?id=com.company.b"
                ),
                height=120,
            )
            comparison_review_limit = st.slider(
                "Newest reviews per feed for each company",
                min_value=0,
                max_value=500,
                value=100,
                step=1,
                help="Each company uses the four automatic feeds. Up to 500 newest reviews can be requested from each feed.",
                key="comparison_review_count_v1",
            )
            compare_submit = st.form_submit_button(
                "Fetch and compare companies",
                type="primary",
            )

        if compare_submit:
            comparison_items, comparison_errors = parse_comparison_entries(comparison_urls)
            if comparison_errors:
                for error in comparison_errors:
                    st.error(error)
            elif comparison_review_limit == 0:
                st.error("Choose at least one review per feed before fetching.")
            else:
                clear_selected_source()
                st.session_state["source_url_input_v2"] = ""
                st.session_state.pop("source_csv_upload_v2", None)
                st.session_state["comparison_items_v1"] = comparison_items
                st.session_state["comparison_active_v1"] = True
                st.session_state["comparison_channel_v1"] = "google_play"
                comparison_results = []
                for company in comparison_items:
                    result = fetch_and_analyze_play_store_app(
                        company["app_id"],
                        company["app_url"],
                        int(comparison_review_limit),
                    )
                    comparison_results.append({**company, **result})
                st.session_state["comparison_results_v1"] = comparison_results
                st.rerun()
elif is_google_business:
    with st.expander("Compare multiple Google Business profiles", expanded=False):
        st.caption(
            "Enter two or more Google Maps business listing URLs, one per line. Add an optional label before a vertical bar."
        )
        with st.form("compare-google-business-form-v1"):
            comparison_urls = st.text_area(
                "Google Maps business URLs to compare",
                key="comparison_google_business_urls_input_v1",
                placeholder=(
                    "Company A | https://www.google.com/maps/place/Business+A/...\n"
                    "Company B | https://www.google.com/maps/place/Business+B/..."
                ),
                height=120,
            )
            comparison_review_limit = st.slider(
                "Maximum newest reviews per profile",
                min_value=0,
                max_value=5000,
                value=200,
                step=1,
                help="Each profile is scraped separately through the configured Google Reviews Scraper Pro service. Google may expose fewer reviews than requested.",
                key="comparison_google_business_review_count_v1",
            )
            compare_submit = st.form_submit_button(
                "Fetch and compare profiles",
                type="primary",
            )

        if compare_submit:
            comparison_items, comparison_errors = parse_google_business_comparison_entries(comparison_urls)
            if comparison_errors:
                for error in comparison_errors:
                    st.error(error)
            elif comparison_review_limit == 0:
                st.error("Choose at least one review per profile before fetching.")
            else:
                clear_selected_source()
                st.session_state["source_url_input_v2"] = ""
                st.session_state.pop("source_csv_upload_v2", None)
                st.session_state["comparison_items_v1"] = comparison_items
                st.session_state["comparison_active_v1"] = True
                st.session_state["comparison_channel_v1"] = "google_business"
                comparison_results = []
                for company in comparison_items:
                    result = fetch_and_analyze_google_business(
                        company["app_id"],
                        company["app_url"],
                        int(comparison_review_limit),
                    )
                    comparison_results.append({**company, **result})
                st.session_state["comparison_results_v1"] = comparison_results
                st.rerun()

with st.form("source-selection-v2"):
    url_col, csv_col = st.columns([3, 2])
    with url_col:
        source_url = st.text_input(
            "2. Listing URL",
            key="source_url_input_v2",
            placeholder=(
                "https://www.google.com/maps/place/Business+Name/..."
                if is_google_business
                else "https://play.google.com/store/apps/details?id=com.example.app"
            ),
            disabled=not is_supported_channel,
        )
    with csv_col:
        source_csv = st.file_uploader(
            "Or upload a CSV",
            type=["csv"],
            key="source_csv_upload_v2",
            disabled=not is_play_store,
            help="CSV import is currently available for Google Play only.",
        )
    use_source = st.form_submit_button("Use source", disabled=not is_supported_channel)

if use_source:
    if source_url.strip() and source_csv is not None:
        clear_selected_source()
        st.error("Use either a listing URL or a CSV file at a time. Remove one, then click Use source again.")
    elif source_url.strip() and is_google_business:
        try:
            business_url = validate_google_maps_url(source_url)
            business_id = hashlib.sha256(business_url.encode("utf-8")).hexdigest()[:20]
            st.session_state["app_id"] = f"gbp-{business_id}"
            st.session_state["app_url"] = business_url
            st.session_state["source_mode"] = "google_business_url"
            st.session_state["pending_csv_reviews"] = []
            st.session_state["comparison_active_v1"] = False
            st.session_state.pop("review_count_limit_v2", None)
            st.success("Google Business Profile listing selected.")
        except GoogleBusinessScraperError as exc:
            clear_selected_source()
            st.error(str(exc))
    elif source_url.strip():
        parsed_id, parse_error = parse_play_store_app_id(source_url)
        if parse_error:
            clear_selected_source()
            st.error(parse_error)
        else:
            st.session_state["app_id"] = parsed_id
            st.session_state["app_url"] = source_url.strip()
            st.session_state["source_mode"] = "url"
            st.session_state["pending_csv_reviews"] = []
            st.session_state["comparison_active_v1"] = False
            st.session_state["comparison_items_v1"] = []
            st.session_state.pop("review_count_limit_v2", None)
            st.success("Play Store listing selected.")
    elif source_csv is not None:
        try:
            csv_rows = pd.read_csv(BytesIO(source_csv.getvalue())).to_dict(orient="records")
            imported_reviews = normalize_reviews(
                csv_rows,
                fallback_language="auto",
                allow_no_rating=True,
            )
            if not imported_reviews:
                clear_selected_source()
                st.error("This CSV has no usable review text. Check for a review_text or content column.")
            else:
                csv_id = hashlib.sha256(source_csv.getvalue()).hexdigest()[:20]
                st.session_state["app_id"] = f"csv-{csv_id}"
                st.session_state["app_url"] = f"CSV import: {source_csv.name}"
                st.session_state["source_mode"] = "csv"
                st.session_state["pending_csv_reviews"] = imported_reviews
                st.session_state["comparison_active_v1"] = False
                st.session_state["comparison_items_v1"] = []
                st.session_state.pop("review_count_limit_v2", None)
                st.success(f"CSV ready: {len(imported_reviews):,} written reviews found.")
        except Exception as exc:
            clear_selected_source()
            st.error(f"Couldn't read this CSV file: {exc}")
    else:
        clear_selected_source()
        st.error("Paste a Play Store URL or upload a CSV, then click Use source.")

app_id = st.session_state.get("app_id", "")
source_mode = st.session_state.get("source_mode", "")
all_reviews: list[dict] = []

if app_id and ((is_play_store and source_mode in {"url", "csv"}) or (is_google_business and source_mode == "google_business_url")):
    if source_mode == "google_business_url":
        selected_sources = ensure_google_business_source(app_id, st.session_state["app_url"])
    elif source_mode == "url":
        source_specs = list(PLAY_STORE_FEEDS.values())
        selected_sources = ensure_play_store_sources(
            app_id, st.session_state["app_url"], source_specs
        )
    elif source_mode == "csv":
        source_specs = [("in", "auto")]
        selected_sources = ensure_play_store_sources(
            app_id, st.session_state["app_url"], source_specs
        )

    last_result = st.session_state.pop("last_fetch_result_v2", None)
    if last_result and last_result.get("app_id") == app_id:
        outcomes = last_result.get("outcomes", [])
        received = sum(item["count"] for item in outcomes if item["status"] != "failed")
        if received:
            st.success(
                f"Fetch finished: {received:,} feed results returned. Duplicate reviews are saved once; "
                "the dashboard count below is unique."
            )
        elif outcomes and all(item["status"] != "failed" for item in outcomes):
            st.info("The fetch completed, but no written reviews were returned.")
        with st.expander(
            "Per-region fetch details" if is_play_store else "Scraper fetch details",
            expanded=False,
        ):
            st.caption(
                "These rows describe the separate Play Store region requests. The dashboard combines all English regions into one English review count."
                if is_play_store
                else "The result shown is from the Google Business scraper service."
            )
            for item in outcomes:
                if item["status"] == "failed":
                    st.error(f"{item['feed']}: {item['detail']}")
                else:
                    st.caption(f"{item['feed']}: {item['count']:,} written review results")
        if last_result.get("metadata_error"):
            st.warning(f"Store-wide rating and install details were not refreshed: {last_result['metadata_error']}")
        if last_result.get("analysis_error"):
            st.error(f"Reviews were saved, but local sentiment analysis could not finish: {last_result['analysis_error']}")

    if source_mode == "google_business_url":
        slider_max = 5000
        slider_default = 200
        slider_label = "3. Maximum number of Google Business reviews to fetch"
        slider_help = (
            "The selected limit is sent to the scraper service. Google may show only a subset, and the scraper's "
            "stored review history or account/session limits may reduce what it returns."
        )
    elif source_mode == "url":
        slider_max = 500
        slider_default = 200
        slider_label = "3. Number of newest reviews per automatic feed"
        slider_help = (
            "The free collector can request up to 500 newest reviews per feed. All means up to 500 from each "
            "of the four automatic feeds; overlapping reviews are deduplicated. This is not a guarantee of full history."
        )
    else:
        slider_max = len(st.session_state.get("pending_csv_reviews", []))
        slider_default = slider_max
        slider_label = "3. Number of reviews to import from this CSV"
        slider_help = "Reviews are imported newest first when the CSV includes dates. All selects every usable row."

    st.subheader("3. Choose review count")
    if slider_max > 0:
        review_limit = st.slider(
            slider_label,
            min_value=0,
            max_value=slider_max,
            value=min(slider_default, slider_max),
            step=1,
            help=slider_help,
            key="review_count_limit_v2",
        )
        if review_limit == slider_max:
            selected_count_label = (
                "all available reviews (up to 500 per feed)"
                if source_mode == "url"
                else "all reviews up to the selected Google Business limit"
                if source_mode == "google_business_url"
                else "all usable reviews in the uploaded CSV"
            )
        else:
            selected_count_label = (
                f"{review_limit:,} reviews per feed"
                if source_mode == "url"
                else f"up to {review_limit:,} Google Business reviews"
                if source_mode == "google_business_url"
                else f"{review_limit:,} reviews"
            )
        st.caption(f"Selected: {selected_count_label}.")
    else:
        review_limit = 0
        st.info("There are no usable CSV reviews to import.")

    st.subheader("4. Fetch and analyze")
    fetch_label = "Fetch reviews and analyze" if source_mode in {"url", "google_business_url"} else "Import reviews and analyze"
    if st.button(
        fetch_label,
        type="primary",
        disabled=review_limit == 0 or not selected_sources,
        key="fetch_reviews_v2",
    ):
        if source_mode == "google_business_url":
            fetch_result = fetch_and_analyze_google_business(
                app_id, st.session_state["app_url"], int(review_limit)
            )
            outcomes = fetch_result["outcomes"]
            metadata_error = ""
            analysis_error = fetch_result["analysis_error"]
            if fetch_result.get("warning"):
                st.warning(f"Scraper limitation: {fetch_result['warning']}")
        elif source_mode == "url":
            fetch_result = fetch_and_analyze_play_store_app(
                app_id,
                st.session_state["app_url"],
                int(review_limit),
            )
            outcomes = fetch_result["outcomes"]
            metadata_error = fetch_result["metadata_error"]
            analysis_error = fetch_result["analysis_error"]
        else:
            outcomes: list[dict[str, str | int]] = []
            metadata_error = ""
            pending_reviews = st.session_state.get("pending_csv_reviews", [])
            review_frame = pd.DataFrame(pending_reviews)
            if not review_frame.empty and "review_date" in review_frame:
                review_frame["_sort_date"] = pd.to_datetime(review_frame["review_date"], errors="coerce", utc=True)
                review_frame = review_frame.sort_values("_sort_date", ascending=False, na_position="last")
            chosen_reviews = review_frame.drop(columns=["_sort_date"], errors="ignore").head(int(review_limit))
            source = selected_sources[0]
            started_at = db.utc_now()
            imported_reviews = chosen_reviews.to_dict(orient="records")
            db.upsert_reviews(source["source_key"], imported_reviews)
            db.mark_source_synced(source["source_key"])
            db.record_refresh(
                source["source_key"],
                started_at,
                len(imported_reviews),
                None,
                "success" if imported_reviews else "empty",
            )
            outcomes.append(
                {"feed": "Uploaded CSV", "count": len(imported_reviews), "status": "success", "detail": ""}
            )
            analysis_error = analyze_saved_reviews(app_id)

        if analysis_error:
            st.session_state["analysis_error_for_app"] = app_id
        else:
            st.session_state.pop("analysis_error_for_app", None)

        st.session_state["last_fetch_result_v2"] = {
            "app_id": app_id,
            "outcomes": outcomes,
            "metadata_error": metadata_error,
            "analysis_error": analysis_error,
        }
        st.rerun()

    if source_mode == "google_business_url":
        st.caption(
            "Reviews are requested through the separate Google Business scraper service. The fetched review copy is saved in this app's configured database (SQLite or Supabase) and reused on later visits."
        )
    elif source_mode == "url":
        st.caption(
            "Reviews are fetched newest first from the India-English, US-English, UK-English, and India-Hindi feeds. "
            "Hinglish may appear within those feeds; the local sentiment model supports Hinglish wording."
        )
    else:
        st.caption("The uploaded file is stored with this listing in the selected database. Its review text is analyzed locally.")

    expected_device = "google_business" if is_google_business else "android"
    all_reviews = [
        row for row in db.get_reviews(app_id)
        if row.get("device") == expected_device
    ]
if app_id and ((is_play_store and source_mode in {"url", "csv"}) or (is_google_business and source_mode == "google_business_url")):
    st.divider()
    st.subheader("5. Review intelligence")
    frame = pd.DataFrame(all_reviews)
    if frame.empty:
        st.info("No written reviews have been saved for this source yet.")
        store_metrics = db.get_play_store_metrics(app_id) if is_play_store else None
        metric_cols = st.columns(4)
        if is_play_store:
            metric_cols[0].metric("Play Store installs", (store_metrics or {}).get("installs_display") or "—")
        else:
            metric_cols[0].metric("Collected listing", "Google Business")
        average_rating = (store_metrics or {}).get("average_rating")
        metric_cols[1].metric(
            "Average store rating" if is_play_store else "Average review rating",
            f"{average_rating:.2f} / 5" if average_rating is not None else "—",
        )
        rating_count = (store_metrics or {}).get("rating_count")
        metric_cols[2].metric(
            "All star ratings" if is_play_store else "Written reviews with ratings",
            f"{rating_count:,}" if rating_count is not None else "—",
        )
        metric_cols[3].metric("Collected written reviews", "0")
        language_cols = st.columns(3)
        for column, language in zip(language_cols, LANGUAGE_LABELS):
            column.metric(f"{language} written reviews", "0")
        if store_metrics:
            st.caption(
                f"Store-wide figures from the India-English listing, last refreshed {store_metrics['checked_at']}. "
                "Ratings include people who left a star rating without writing a review. "
                "Installs are shown using Google's public range."
            )
        elif is_play_store:
            st.caption("Store-wide figures appear after fetching a Play Store URL.")
        else:
            st.caption(
                "Google Business rating figures are calculated only from collected written reviews; "
                "the scraper does not provide the listing-wide rating summary."
            )
        histogram = (store_metrics or {}).get("histogram") or []
        if len(histogram) == 5 and sum(histogram) > 0:
            ratings_chart = pd.DataFrame(
                {"Stars": ["1", "2", "3", "4", "5"], "Ratings": histogram}
            )
            st.plotly_chart(
                px.bar(
                    ratings_chart,
                    x="Stars",
                    y="Ratings",
                    title="All Play Store ratings (India listing)",
                    color_discrete_sequence=["#e6a23c"],
                ),
                use_container_width=True,
            )
    else:
        frame["rating"] = pd.to_numeric(frame["rating"], errors="coerce")
        frame["review_date_parsed"] = pd.to_datetime(
            frame["review_date"], errors="coerce", utc=True
        )

        unanalyzed_rows = [
            row for row in all_reviews
            if row.get("review_text") and not row.get("sentiment")
        ]
        if unanalyzed_rows:
            if st.session_state.get("analysis_error_for_app") == app_id:
                st.error("Some reviews still need sentiment analysis.")
                if st.button("Retry local sentiment analysis", key="retry_analysis_v2"):
                    st.session_state.pop("analysis_error_for_app", None)
                    st.rerun()
            else:
                try:
                    with st.spinner(f"Analyzing {len(unanalyzed_rows):,} saved reviews locally…"):
                        output = classify_texts([row["review_text"] for row in unanalyzed_rows])
                        for row, result in zip(unanalyzed_rows, output):
                            db.save_sentiment(
                                row["source_key"],
                                row["review_id"],
                                result["sentiment"],
                                result["score"],
                                MODEL_NAME,
                            )
                    st.rerun()
                except SentimentModelError as exc:
                    st.session_state["analysis_error_for_app"] = app_id
                    st.error(str(exc))

        frame = pd.DataFrame(all_reviews)
        frame["rating"] = pd.to_numeric(frame["rating"], errors="coerce")
        frame["review_date_parsed"] = pd.to_datetime(
            frame["review_date"], errors="coerce", utc=True
        )
        frame["review_language"] = frame.apply(
            lambda row: detect_review_language(row.to_dict()), axis=1
        )
        store_metrics = db.get_play_store_metrics(app_id) if is_play_store else None
        analyzed_count = int(frame["sentiment"].notna().sum())
        written_count = int(len(frame))
        metric_cols = st.columns(4)
        if is_play_store:
            metric_cols[0].metric("Play Store installs", (store_metrics or {}).get("installs_display") or "—")
        else:
            metric_cols[0].metric("Collected listing", "Google Business")
        average_rating = (store_metrics or {}).get("average_rating")
        metric_cols[1].metric(
            "Average store rating" if is_play_store else "Average written-review rating",
            f"{average_rating:.2f} / 5" if average_rating is not None else (
                f"{frame['rating'].dropna().mean():.2f} / 5" if frame["rating"].notna().any() else "—"
            ),
        )
        rating_count = (store_metrics or {}).get("rating_count")
        metric_cols[2].metric(
            "All star ratings" if is_play_store else "Written reviews with ratings",
            f"{rating_count:,}" if rating_count is not None else f"{int(frame['rating'].notna().sum()):,}",
        )
        metric_cols[3].metric("Collected written reviews", f"{written_count:,}")
        language_cols = st.columns(3)
        for column, language in zip(language_cols, LANGUAGE_LABELS):
            language_count = int((frame["review_language"] == language).sum())
            column.metric(f"{language} written reviews", f"{language_count:,}")
        st.caption(
            "English counts combine India, US, and UK feeds. Each saved review is counted once. Hindi and Hinglish labels are inferred from the review text."
        )
        if store_metrics:
            st.caption(
                f"Store-wide figures from the India-English listing, last refreshed {store_metrics['checked_at']}. "
                "The average, rating count, and star distribution include people who left a rating without writing a review. "
                "Installs are shown using Google's public range."
            )
        elif is_google_business:
            st.caption(
                "Google Business rating figures below are calculated only from the written reviews returned by the scraper. "
                "The scraper API does not provide the business's overall star rating or unrated review counts."
            )
        else:
            st.caption(
                "Store-wide install and rating figures appear after fetching a Play Store URL. "
                "The written-review count is the unique number saved in this database."
            )

        chart_left, chart_right = st.columns(2)
        histogram = (store_metrics or {}).get("histogram") or []
        if is_google_business:
            histogram = [int((frame["rating"] == star).sum()) for star in range(1, 6)]
        if len(histogram) == 5 and sum(histogram) > 0:
            ratings_chart = pd.DataFrame(
                {
                    "Stars": ["1", "2", "3", "4", "5"],
                    "Ratings": histogram,
                }
            )
            with chart_left:
                st.plotly_chart(
                    px.bar(
                        ratings_chart,
                        x="Stars",
                        y="Ratings",
                    title="All Play Store ratings (India listing)" if is_play_store else "Google Business written-review ratings",
                        color_discrete_sequence=["#e6a23c"],
                    ),
                    use_container_width=True,
                )
        else:
            with chart_left:
                st.info("No star-rating distribution is available for this listing sample.")

        if analyzed_count:
            sentiment_chart = (
                frame["sentiment"]
                .dropna()
                .value_counts()
                .reindex(["positive", "neutral", "negative"], fill_value=0)
                .rename_axis("Sentiment")
                .reset_index(name="Reviews")
            )
            with chart_right:
                st.plotly_chart(
                    px.bar(
                        sentiment_chart,
                        x="Sentiment",
                        y="Reviews",
                        color="Sentiment",
                        title="Sentiment in collected review text",
                        color_discrete_map={
                            "positive": "#168a64",
                            "neutral": "#748094",
                            "negative": "#cf5360",
                        },
                    ),
                    use_container_width=True,
                )
        else:
            with chart_right:
                st.info("No review text has been analyzed yet.")

        analyzed_frame = frame[frame["sentiment"].notna()].copy()
        if not analyzed_frame.empty:
            analyzed_frame["week"] = (
                analyzed_frame["review_date_parsed"].dt.to_period("W").dt.start_time
            )
            weekly = (
                analyzed_frame.dropna(subset=["week"])
                .groupby(["week", "sentiment"], as_index=False)
                .size()
                .rename(columns={"size": "Reviews"})
            )
            if not weekly.empty:
                st.plotly_chart(
                    px.line(
                        weekly,
                        x="week",
                        y="Reviews",
                        color="sentiment",
                        markers=True,
                        title="Review-text sentiment over time",
                        color_discrete_map={
                            "positive": "#168a64",
                            "neutral": "#748094",
                            "negative": "#cf5360",
                        },
                    ),
                    use_container_width=True,
                )

        st.subheader("Positive and negative keywords")
        st.caption(
            "The supplied keyword lists are matched against saved review text. Counts are distinct reviews containing each word or phrase, split into the three language groups above. Repeated mentions in one review count once."
            " A keyword match is not a model sentiment judgment; negation and context can change what a phrase means. Use search to read the matching reviews."
        )
        keyword_rows = count_curated_keywords(frame.to_dict(orient="records"))
        positive_frame = pd.DataFrame(
            [row for row in keyword_rows if row["category"] == "positive"]
        ).rename(
            columns={
                "keyword": "Keyword or phrase",
                "reviews": "Reviews containing it",
            }
        )
        negative_frame = pd.DataFrame(
            [row for row in keyword_rows if row["category"] == "negative"]
        ).rename(
            columns={
                "keyword": "Keyword or phrase",
                "reviews": "Reviews containing it",
            }
        )
        positive_frame = positive_frame.sort_values(
            ["Reviews containing it", "Keyword or phrase"],
            ascending=[False, True],
        )
        negative_frame = negative_frame.sort_values(
            ["Reviews containing it", "Keyword or phrase"],
            ascending=[False, True],
        )
        keyword_columns = [
            "Keyword or phrase",
            "Reviews containing it",
            "English",
            "Hindi",
            "Hinglish",
        ]
        positive_tab, negative_tab = st.tabs(["Positive keywords", "Negative keywords"])
        with positive_tab:
            st.dataframe(
                positive_frame[keyword_columns],
                use_container_width=True,
                hide_index=True,
                height=420,
            )
        with negative_tab:
            st.dataframe(
                negative_frame[keyword_columns],
                use_container_width=True,
                hide_index=True,
                height=420,
            )

        keyword_query = st.text_input(
            "Search for a keyword or phrase to see matching reviews",
            key="keyword_review_search_v1",
            placeholder="For example: refund pending, excellent, or service nahi mili",
        )
        if keyword_query.strip():
            matching_reviews = search_reviews_by_keyword(
                frame.to_dict(orient="records"), keyword_query
            )
            st.caption(f"{len(matching_reviews):,} saved reviews contain “{keyword_query.strip()}”.")
            if matching_reviews:
                matching_frame = pd.DataFrame(matching_reviews)
                st.dataframe(
                    matching_frame[
                        ["review_date", "review_language", "rating", "sentiment", "review_text"]
                    ].rename(
                        columns={
                            "review_date": "Date",
                            "review_language": "Language",
                            "rating": "Stars",
                            "sentiment": "Text sentiment",
                            "review_text": "Review",
                        }
                    ),
                    use_container_width=True,
                    hide_index=True,
                    height=420,
                )
            else:
                st.info("No saved reviews contain that word or phrase.")

        st.subheader("Key phrases and themes")
        st.caption(
            "The caregiving-focused phrase library checks saved reviews separately from the general keyword list. "
            "Counts are distinct reviews; one review can appear under more than one theme. Polarity and resolution are heuristic cues."
        )
        theme_summary, phrase_summary, theme_evidence = analyze_review_themes(
            frame.to_dict(orient="records")
        )
        if not theme_summary:
            st.info(
                "No caregiving starter-library phrases matched this sample. This does not mean there are no concerns; "
                "the phrase lists can be expanded in review_intel/themes.py."
            )
        else:
            summary_frame = pd.DataFrame(theme_summary).rename(
                columns={
                    "theme": "Theme",
                    "severity": "Attention level",
                    "negative_reviews": "Negative reviews",
                    "positive_reviews": "Positive reviews",
                    "mixed_reviews": "Mixed reviews",
                    "unclear_reviews": "Unclear mentions",
                    "reviews_with_theme": "Reviews mentioning theme",
                    "sample_share_pct": "Share of sample (%)",
                }
            )
            st.dataframe(summary_frame, use_container_width=True, hide_index=True)

            with st.expander("Important phrases", expanded=False):
                phrase_frame = pd.DataFrame(phrase_summary).rename(
                    columns={
                        "theme": "Theme",
                        "phrase": "Matched phrase",
                        "negative_reviews": "Negative reviews",
                        "positive_reviews": "Positive reviews",
                        "mixed_reviews": "Mixed reviews",
                        "unclear_reviews": "Unclear mentions",
                        "reviews": "Reviews mentioning phrase",
                    }
                )
                st.dataframe(phrase_frame, use_container_width=True, hide_index=True)

            with st.expander("Review excerpts and context", expanded=False):
                polarity_labels = {
                    "negative": "Negative",
                    "positive": "Positive",
                    "mixed": "Mixed",
                    "unclear": "Unclear",
                }
                selected_polarities = st.multiselect(
                    "Show mention types",
                    options=list(polarity_labels),
                    default=list(polarity_labels),
                    format_func=lambda value: polarity_labels[value],
                    key="theme-polarity-filter-v1",
                )
                selected_themes = st.multiselect(
                    "Show themes",
                    options=[item["theme"] for item in THEME_LIBRARY],
                    default=[item["theme"] for item in theme_summary],
                    key="theme-category-filter-v1",
                )
                evidence_frame = pd.DataFrame(theme_evidence)
                evidence_frame = evidence_frame[
                    evidence_frame["polarity"].isin(selected_polarities)
                    & evidence_frame["theme"].isin(selected_themes)
                ]
                evidence_columns = [
                    "review_date",
                    "rating",
                    "theme",
                    "severity",
                    "polarity",
                    "target",
                    "resolution",
                    "phrases",
                    "excerpt",
                ]
                if evidence_frame.empty:
                    st.info("No matching excerpts for these filters.")
                else:
                    st.dataframe(
                        evidence_frame[evidence_columns].rename(
                            columns={
                                "review_date": "Date",
                                "rating": "Stars",
                                "theme": "Theme",
                                "severity": "Attention level",
                                "polarity": "Context label",
                                "target": "Likely target",
                                "resolution": "Resolution cue",
                                "phrases": "Matched phrases",
                                "excerpt": "Review excerpt",
                            }
                        ),
                        use_container_width=True,
                        hide_index=True,
                    )

        st.subheader("Possible anomaly signals")
        signals = find_anomaly_signals(frame.to_dict(orient="records"))
        if signals:
            st.caption(
                "These counts are clues for human inspection. They do not prove that reviews are fake or coordinated."
            )
            signal_counts = (
                pd.DataFrame(signals)["signal"]
                .value_counts()
                .rename_axis("Signal")
                .reset_index(name="Reviews flagged")
            )
            st.dataframe(signal_counts, use_container_width=True, hide_index=True)
        else:
            st.caption("No repeated-text, rating/text mismatch, or unusually large daily-volume signals were found.")

        with st.expander("Export written reviews", expanded=False):
            st.caption("Individual reviews are hidden from the dashboard tables; this optional export contains the collected text.")
            render_download_button(frame, app_id)

    runs = db.get_refresh_runs(app_id)
    if runs:
        st.subheader("Refresh history")
        st.caption(
            "These rows show the country-specific requests used to collect reviews. English review counts are combined above."
        )
        runs_frame = pd.DataFrame(runs)
        runs_frame["feed"] = runs_frame.apply(
            lambda row: play_feed_label(row.get("country", COUNTRY_CODE), row.get("language", "")),
            axis=1,
        )
        st.dataframe(
            runs_frame[["finished_at", "feed", "review_count", "status", "detail"]].rename(
                columns={
                    "finished_at": "Finished",
                    "feed": "Feed",
                    "review_count": "Reviews received",
                    "status": "Status",
                    "detail": "Details",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

comparison_channel = st.session_state.get("comparison_channel_v1", "")
comparison_active_for_channel = bool(
    st.session_state.get("comparison_active_v1")
    and ((is_play_store and comparison_channel == "google_play")
         or (is_google_business and comparison_channel == "google_business"))
)
if comparison_active_for_channel:
    comparison_items = st.session_state.get("comparison_items_v1", [])
    comparison_results = st.session_state.get("comparison_results_v1", [])
    st.divider()
    st.header("Company comparison")
    st.caption(
        "Sentiment counts use collected written reviews. Average rating and star distribution are calculated from the written-review sample returned for each Google Business profile."
        if is_google_business
        else "Sentiment counts use collected written reviews. Average rating, total star-rating count, and the star chart come from each Play Store listing and include rating-only submissions."
    )

    result_by_id = {result["app_id"]: result for result in comparison_results}
    with st.expander("Fetch results by company", expanded=False):
        for company in comparison_items:
            result = result_by_id.get(company["app_id"], {})
            outcomes = result.get("outcomes", [])
            received = sum(
                outcome["count"]
                for outcome in outcomes
                if outcome["status"] != "failed"
            )
            st.markdown(f"**{company['label']}** — {company['app_url']}")
            st.caption(f"{received:,} feed results received; duplicate reviews are saved once.")
            if result.get("metadata_error"):
                st.warning(f"Store rating details were not refreshed: {result['metadata_error']}")
            if result.get("warning"):
                st.warning(f"Scraper limitation: {result['warning']}")
            if result.get("analysis_error"):
                st.warning(f"Some review text could not be analyzed: {result['analysis_error']}")
            for outcome in outcomes:
                if outcome["status"] == "failed":
                    st.error(f"{outcome['feed']}: {outcome['detail']}")

    reviews_by_id: dict[str, list[dict]] = {}
    comparison_summaries = []
    for company in comparison_items:
        expected_device = "google_business" if is_google_business else "android"
        reviews = [
            row for row in db.get_reviews(company["app_id"])
            if row.get("device") == expected_device
        ]
        reviews_by_id[company["app_id"]] = reviews
        summary_builder = (
            build_google_business_company_summary if is_google_business else build_company_summary
        )
        summary_kwargs = {
            "label": company["label"],
            "app_id": company["app_id"],
            "app_url": company["app_url"],
            "reviews": reviews,
        }
        if is_play_store:
            summary_kwargs["store_metrics"] = db.get_play_store_metrics(company["app_id"])
        comparison_summaries.append(summary_builder(**summary_kwargs))

    summary_frame = pd.DataFrame(comparison_summaries).rename(
        columns={
            "company": "Company",
            "app_id": "Profile ID" if is_google_business else "Package ID",
            "app_url": "Google Business URL" if is_google_business else "Play Store URL",
            "written_reviews": "Collected written reviews",
            "positive_reviews": "Positive text",
            "neutral_reviews": "Neutral text",
            "negative_reviews": "Negative text",
            "average_rating": "Average written-review rating" if is_google_business else "Average store rating",
            "rating_count": "Written reviews with ratings" if is_google_business else "Total star ratings",
            "installs_display": "Public installs range",
        }
    )
    st.subheader("Company metrics")
    summary_columns = (
        [
            "Company",
            "Package ID",
            "Play Store URL",
            "Collected written reviews",
            "Positive text",
            "Neutral text",
            "Negative text",
            "Average store rating",
            "Total star ratings",
            "Public installs range",
        ]
        if is_play_store
        else [
            "Company",
            "Profile ID",
            "Google Business URL",
            "Collected written reviews",
            "Positive text",
            "Neutral text",
            "Negative text",
            "Average written-review rating",
            "Written reviews with ratings",
        ]
    )
    st.dataframe(
        summary_frame[summary_columns],
        use_container_width=True,
        hide_index=True,
    )

    chart_left, chart_right = st.columns(2)
    sentiment_rows = [
        {
            "Company": summary["company"],
            "Sentiment": sentiment.title(),
            "Reviews": summary[f"{sentiment}_reviews"],
        }
        for summary in comparison_summaries
        for sentiment in ("positive", "neutral", "negative")
    ]
    sentiment_chart_frame = pd.DataFrame(sentiment_rows)
    if not sentiment_chart_frame.empty and sentiment_chart_frame["Reviews"].sum() > 0:
        with chart_left:
            st.plotly_chart(
                px.bar(
                    sentiment_chart_frame,
                    x="Company",
                    y="Reviews",
                    color="Sentiment",
                    barmode="group",
                    title="Sentiment in collected written reviews",
                    color_discrete_map={
                        "Positive": "#168a64",
                        "Neutral": "#748094",
                        "Negative": "#cf5360",
                    },
                ),
                use_container_width=True,
            )
    else:
        with chart_left:
            st.info("No saved written reviews are available for sentiment comparison yet.")

    star_rows = [
        {
            "Company": summary["company"],
            "Stars": f"{star_count} star" if star_count == 1 else f"{star_count} stars",
            "Ratings": count,
        }
        for summary in comparison_summaries
        for star_count, count in enumerate(summary["histogram"], start=1)
    ]
    star_chart_frame = pd.DataFrame(star_rows)
    if not star_chart_frame.empty and star_chart_frame["Ratings"].sum() > 0:
        with chart_right:
            st.plotly_chart(
                px.bar(
                    star_chart_frame,
                    x="Company",
                    y="Ratings",
                    color="Stars",
                    barmode="group",
                    title="Google Business written-review star ratings" if is_google_business else "All Play Store star ratings",
                    color_discrete_sequence=px.colors.sequential.Oranges,
                ),
                use_container_width=True,
            )
    else:
        with chart_right:
            st.info(
                "No star ratings are available in these fetched Google Business reviews yet."
                if is_google_business
                else "No Play Store star-distribution figures are available for these listings yet."
            )

    st.subheader("Keyword counts by company URL")
    st.caption(
        "Each row shows how many distinct saved reviews for that URL contain the listed word or phrase. Keyword matches are not sentiment judgments."
    )
    keyword_comparison_rows = build_keyword_comparison_rows(
        [
            {
                **company,
                "reviews": reviews_by_id[company["app_id"]],
            }
            for company in comparison_items
        ]
    )
    keyword_comparison_frame = pd.DataFrame(keyword_comparison_rows).rename(
        columns={
            "keyword": "Keyword or phrase",
            "company": "Company",
            "app_id": "Profile ID" if is_google_business else "Package ID",
            "url": "Google Business URL" if is_google_business else "Play Store URL",
            "reviews": "Reviews containing it",
        }
    )
    show_zero_keyword_counts = st.checkbox(
        "Include keywords with zero matches",
        value=False,
        key="compare_show_zero_keywords_v1",
    )
    if not show_zero_keyword_counts:
        keyword_comparison_frame = keyword_comparison_frame[
            keyword_comparison_frame["Reviews containing it"] > 0
        ]
    positive_keyword_tab, negative_keyword_tab = st.tabs(
        ["Positive keyword matches", "Negative keyword matches"]
    )
    keyword_table_columns = [
        "Keyword or phrase",
        "Company",
        "Profile ID" if is_google_business else "Package ID",
        "Google Business URL" if is_google_business else "Play Store URL",
        "Reviews containing it",
    ]
    with positive_keyword_tab:
        positive_matches = keyword_comparison_frame[
            keyword_comparison_frame["category"] == "positive"
        ].sort_values(["Reviews containing it", "Keyword or phrase"], ascending=[False, True])
        if positive_matches.empty:
            st.info("No positive-list keywords matched these saved reviews yet.")
        else:
            st.dataframe(
                positive_matches[keyword_table_columns],
                use_container_width=True,
                hide_index=True,
                height=420,
            )
    with negative_keyword_tab:
        negative_matches = keyword_comparison_frame[
            keyword_comparison_frame["category"] == "negative"
        ].sort_values(["Reviews containing it", "Keyword or phrase"], ascending=[False, True])
        if negative_matches.empty:
            st.info("No negative-list keywords matched these saved reviews yet.")
        else:
            st.dataframe(
                negative_matches[keyword_table_columns],
                use_container_width=True,
                hide_index=True,
                height=420,
            )

    comparison_keyword_query = st.text_input(
        "Search a keyword to see matching reviews for every profile" if is_google_business else "Search a keyword to see matching reviews for every company",
        key="comparison_keyword_search_v1",
        placeholder="For example: refund pending, excellent, or service nahi mili",
    )
    if comparison_keyword_query.strip():
        search_summaries = []
        search_results_by_id = {}
        for company in comparison_items:
            matches = search_reviews_by_keyword(
                reviews_by_id[company["app_id"]],
                comparison_keyword_query,
            )
            search_results_by_id[company["app_id"]] = matches
            search_summaries.append(
                {
                    "Company": company["label"],
                    ("Profile ID" if is_google_business else "Package ID"): company["app_id"],
                    ("Google Business URL" if is_google_business else "Play Store URL"): company["app_url"],
                    "Matching reviews": len(matches),
                }
            )
        st.dataframe(pd.DataFrame(search_summaries), use_container_width=True, hide_index=True)
        for company in comparison_items:
            matches = search_results_by_id[company["app_id"]]
            with st.expander(f"{company['label']} — {len(matches):,} matching reviews"):
                st.caption(company["app_url"])
                if matches:
                    matches_frame = pd.DataFrame(matches)
                    matches_frame["review_language"] = matches_frame.apply(
                        lambda row: detect_review_language(row.to_dict()), axis=1
                    )
                    st.dataframe(
                        matches_frame[
                            ["review_date", "review_language", "rating", "sentiment", "review_text"]
                        ].rename(
                            columns={
                                "review_date": "Date",
                                "review_language": "Language",
                                "rating": "Stars",
                                "sentiment": "Text sentiment",
                                "review_text": "Review",
                            }
                        ),
                        use_container_width=True,
                        hide_index=True,
                        height=420,
                    )
                else:
                    st.info("No saved reviews for this company contain that word or phrase.")

with st.expander("How to interpret this dashboard"):
    st.markdown(
        """
        - The average and histogram come from Google Play's listing summary and include rating-only submissions; they are not calculated from the fetched written-review sample.
        - The install count is shown as the public range Google Play returns, not an exact download total.
        - Sentiment describes review wording, not a reviewer's intent. The model may miss sarcasm, mixed experiences, or language nuances.
        - The four Play Store feeds are fetched automatically. Hinglish is not a separate Play Store feed.
        - Keyword, theme, and anomaly counts are clues for review, not proof of manipulation or misconduct.
        - The review collector is unofficial, uses an undocumented endpoint, and may be blocked or stop working.
        """
    )
