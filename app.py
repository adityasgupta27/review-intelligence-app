from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

import pandas as pd
import plotly.express as px
import streamlit as st

from review_intel import database as db
from review_intel import app_store
from review_intel.anomalies import find_anomaly_signals
from review_intel.app_store import AppStoreCollectionError, fetch_reviews as fetch_app_store_reviews
from review_intel.play_store import (
    ReviewCollectionError as PlayStoreCollectionError,
    fetch_reviews as fetch_play_store_reviews,
    normalize_reviews,
)
from review_intel.source_urls import parse_app_store_url, parse_csv_source_url, parse_reddit_url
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
    "Hindi (India)": ("in", "hi"),
    "English (United States)": ("us", "en"),
    "English (United Kingdom)": ("gb", "en"),
}
PLATFORM_OPTIONS = {
    "Google Play": "google_play",
    "Google Business Profile (CSV import)": "google_business_csv",
    "Apple App Store (managed app)": "apple_app_store",
    "Apple App Store (CSV import)": "apple_csv",
    "Reddit (CSV import)": "reddit_csv",
    "Other public reviews (CSV import)": "other_csv",
}
PLATFORM_DEVICES = {
    "google_play": "android",
    "google_business_csv": "google_business",
    "apple_app_store": "apple_store",
    "apple_csv": "apple_store_csv",
    "reddit_csv": "reddit",
    "other_csv": "csv",
}
APPLE_TERRITORIES = {"India": "IND", "United States": "USA", "All territories": ""}
st.set_page_config(
    page_title="Review Intelligence",
    page_icon="📊",
    layout="wide",
)


@st.cache_resource
def initialize_database_once() -> None:
    db.initialize_database()


try:
    initialize_database_once()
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


with st.sidebar:
    st.header("Review data storage")
    st.caption("No paid review-data service is used.")
    st.caption(f"Database: {db.get_backend_name()}")
    if db.get_backend_name() == "Supabase Postgres":
        st.caption("Reviews are saved in your Supabase project; analysis runs locally.")
    else:
        st.caption("Reviews and analysis are saved on this computer.")

st.title("Review Intelligence")
st.write(
    "Collect Google Play reviews, authorized Apple App Store reviews, or import reviews "
    "from Google Business Profile, Reddit, and other public sources. Compare stars with review-text "
    "sentiment, and surface unusual patterns for a person to inspect. The analysis runs locally."
)
st.info(
    "Google Play reviews are separated by storefront and language. Select English feeds for India, "
    "the United States, and the United Kingdom to broaden English coverage. Hinglish is handled "
    "by the local sentiment model, not collected as a separate Play Store feed."
)
if "app_id" not in st.session_state:
    st.session_state.app_id = ""
if "app_url" not in st.session_state:
    st.session_state.app_url = ""
if "source_platform" not in st.session_state:
    st.session_state.source_platform = "google_play"
if st.session_state.source_platform not in PLATFORM_DEVICES:
    st.session_state.source_platform = "google_play"
    st.session_state.app_id = ""
    st.session_state.app_url = ""
if "source_choice" not in st.session_state:
    st.session_state.source_choice = next(
        label for label, value in PLATFORM_OPTIONS.items() if value == st.session_state.source_platform
    )

source_choice = st.selectbox("Review source", options=list(PLATFORM_OPTIONS), key="source_choice")
source_platform = PLATFORM_OPTIONS[source_choice]
if source_platform != st.session_state.source_platform:
    st.session_state.source_platform = source_platform
    st.session_state.app_id = ""
    st.session_state.app_url = ""

if source_platform == "google_play":
    st.warning(
        "Free collection uses an unofficial community scraper. It depends on an "
        "undocumented Google Play endpoint. Google's robots file disallows the endpoint "
        "path, so automated collection may conflict with Google's instructions and may "
        "stop working or be blocked."
    )
elif source_platform == "google_business_csv":
    st.info(
        "This app cannot fetch reviews from a public Google Business Profile URL. Google prohibits "
        "scraping Maps content. The official Business Profile API is only for listings you own or "
        "manage, requires Google's project approval, and limits review content to temporary storage "
        "for up to 30 days without manipulation or aggregation. That conflicts with this app's saved "
        "history and sentiment dashboard. See Google's [API policies](https://developers.google.com/my-business/content/policies), "
        "[access requirements](https://developers.google.com/my-business/content/prereqs), and "
        "[Maps no-scraping terms](https://cloud.google.com/maps-platform/terms). Only import data "
        "you are permitted to use; a CSV does not override platform rules."
    )
elif source_platform == "apple_app_store":
    st.info(
        "The App Store Connect API can read reviews only for apps available to your account. "
        "API access may require a paid Apple Developer Program membership; the app itself adds no fee."
    )
elif source_platform == "apple_csv":
    st.info("For public App Store listings outside your account, add the listing URL and import a CSV file.")
elif source_platform == "reddit_csv":
    st.info(
        "This app cannot scrape Reddit pages. Reddit's [User Agreement](https://redditinc.com/policies/user-agreement) "
        "prohibits scraping without prior written consent. External API access requires approval, and the "
        "[Data API Terms](https://redditinc.com/policies/data-api-terms) limit how Reddit content may be "
        "used; sentiment analysis and saved history need explicit authorization for this use case. Reddit "
        "also says remaining public API access will end in March 2027 ([developer update](https://developers.reddit.com/app-registration)). "
        "If you obtain written approval covering collection, sentiment analysis, and retention, this app "
        "can be updated to use that approved route. Until then, import only data you are permitted to use; "
        "a CSV does not override Reddit's terms."
    )
else:
    st.info("For sources without an authorized free collector, add the source URL and import a review CSV.")

play_feed_labels: list[str] = []
apple_territory = "IND"
use_target = False
canonical_url = ""
parsed_target_id: str | None = None
error = ""

if source_platform == "google_play":
    with st.form("target-google-play"):
        target_url = st.text_input(
            "Google Play app URL or package ID",
            value=(st.session_state.app_url if source_platform == st.session_state.source_platform else ""),
            placeholder="https://play.google.com/store/apps/details?id=com.example.app",
        )
        play_feed_labels = st.multiselect(
            "Review feeds to collect",
            options=list(PLAY_STORE_FEEDS),
            default=list(PLAY_STORE_FEEDS),
            help="Each choice combines a storefront and language. All English feeds and Hindi (India) are selected by default.",
            key="play-feed-selection-v2",
        )
        use_target = st.form_submit_button("Use this app")
    if use_target:
        parsed_target_id, error = parse_play_store_app_id(target_url)
        canonical_url = target_url.strip()
elif source_platform in {"apple_app_store", "apple_csv"}:
    with st.form("target-app-store"):
        target_url = st.text_input(
            "Apple App Store URL or numeric app ID",
            value=(st.session_state.app_url if st.session_state.source_platform == source_platform else ""),
            placeholder="https://apps.apple.com/in/app/example/id123456789",
        )
        territory_label = st.selectbox("App Store territory", options=list(APPLE_TERRITORIES), index=0)
        use_target = st.form_submit_button("Use this app")
    apple_territory = APPLE_TERRITORIES[territory_label]
    if use_target:
        parsed_target_id, canonical_url, error = parse_app_store_url(target_url)
elif source_platform == "reddit_csv":
    with st.form("target-reddit"):
        target_url = st.text_input(
            "Reddit post or subreddit URL",
            value=(st.session_state.app_url if st.session_state.source_platform == source_platform else ""),
            placeholder="https://www.reddit.com/r/example/",
        )
        use_target = st.form_submit_button("Use this Reddit source")
    if use_target:
        parsed_target_id, canonical_url, error = parse_reddit_url(target_url)
else:
    with st.form("target-csv-source"):
        target_url = st.text_input(
            "Source listing URL",
            value=(st.session_state.app_url if st.session_state.source_platform == source_platform else ""),
            placeholder="Paste the Google Business Profile, app listing, or other source URL",
        )
        use_target = st.form_submit_button("Use this source")
    if use_target:
        parsed_target_id, canonical_url, error = parse_csv_source_url(target_url)

if use_target:
    if error:
        st.session_state.app_id = ""
        st.session_state.app_url = ""
        st.error(error)
    else:
        st.session_state.app_id = parsed_target_id or ""
        st.session_state.app_url = canonical_url
        st.session_state.source_platform = source_platform
        st.success("Source selected. You can now collect or import its reviews.")

app_id = st.session_state.app_id
source_platform = st.session_state.source_platform
source_device = PLATFORM_DEVICES[source_platform]
if source_platform in {"apple_app_store", "apple_csv"}:
    apple_territory = APPLE_TERRITORIES[territory_label] if "territory_label" in locals() else "IND"
    source_specs = [(apple_territory.lower() or "all", apple_territory.lower() or "all")]
elif source_platform == "google_play":
    source_specs = [PLAY_STORE_FEEDS[label] for label in play_feed_labels]
else:
    source_specs = [(COUNTRY_CODE, "auto")]

if app_id:
    for country, code in source_specs:
        db.upsert_source(
            app_id=app_id,
            app_url=st.session_state.app_url,
            country=country,
            language=code,
            device=source_device,
        )

    st.subheader("1. Collect recent reviews")
    sources = db.get_sources(app_id)
    selected_sources = [
        source
        for source in sources
        if (source["country"], source["language"]) in source_specs
        and source["device"] == source_device
    ]
    last_fetch_result = st.session_state.pop("last_fetch_result", None)
    if (
        last_fetch_result
        and last_fetch_result.get("app_id") == app_id
        and last_fetch_result.get("platform") == source_platform
    ):
        outcomes = last_fetch_result.get("outcomes", [])
        completed = [item for item in outcomes if item["status"] != "failed"]
        failures = [item for item in outcomes if item["status"] == "failed"]
        received = sum(item["count"] for item in completed)
        st.markdown("**Results by feed**")
        for item in outcomes:
            if item["status"] == "failed":
                st.error(f"{item['feed']}: {item['detail']}")
            else:
                st.caption(f"{item['feed']}: {item['count']} written reviews returned")
        if completed and received == 0 and not failures:
            source_name = "Google Play" if source_platform == "google_play" else "App Store Connect"
            st.warning(
                f"The requests completed, but {source_name} returned no written reviews from these feeds. "
                "The listing may have ratings or downloads without public written reviews, or the scraper "
                "may not be exposing them. Only written review text can be analyzed."
            )
        elif received:
            if source_platform == "google_play":
                st.success(
                    f"Collection finished: {received} review results received across the selected feeds. "
                    "If the same review appeared in multiple feeds, it is saved and analyzed once."
                )
            else:
                st.success(f"Collection finished: {received} written reviews received.")
        if failures:
            st.warning("Some feeds could not be fetched. Their errors are shown above.")

    if source_platform == "google_play":
        st.caption(
            "Each selected storefront-language feed asks for the newest reviews, up to your limit, and saves any "
            "new or changed entries. If Google returns the same review ID from more than one feed, the app stores, "
            "analyzes, and displays it once while retaining all feed labels. The scraper does not provide a dependable "
            "date-range search; old reviews may be missed when the requested limit is too small."
        )
    elif source_platform == "apple_app_store":
        st.caption(
            "The official App Store Connect API returns reviews for apps available to your account. "
            "Apple limits each page to 200 reviews; this app requests up to 500 newest reviews."
        )
        saved_apple_settings = app_store.load_settings()
        with st.expander("Set up your App Store Connect API key", expanded=not bool(saved_apple_settings)):
            st.caption(
                "The key is saved only in this project's local `data/secrets` folder so you can refresh later. "
                "Anyone with access to this Windows account can read it; revoke it in App Store Connect if needed."
            )
            issuer_id = st.text_input(
                "Issuer ID",
                value=saved_apple_settings.get("issuer_id", ""),
                key="apple-issuer-id",
            )
            key_id = st.text_input(
                "Key ID",
                value=saved_apple_settings.get("key_id", ""),
                key="apple-key-id",
            )
            private_key_file = st.file_uploader(
                "App Store Connect private key (.p8)",
                type=["p8"],
                key="apple-private-key-upload",
            )
            save_key_col, remove_key_col = st.columns(2)
            with save_key_col:
                if st.button("Save API key on this computer"):
                    try:
                        app_store.save_settings(
                            issuer_id,
                            key_id,
                            private_key_file.getvalue() if private_key_file else None,
                        )
                        st.success("App Store Connect credentials saved locally.")
                    except AppStoreCollectionError as exc:
                        st.error(str(exc))
            with remove_key_col:
                if st.button("Remove saved API key", disabled=not bool(saved_apple_settings)):
                    try:
                        app_store.delete_settings()
                        st.success("Saved App Store Connect credentials removed.")
                    except AppStoreCollectionError as exc:
                        st.error(str(exc))
    else:
        st.info("This source uses CSV import. Add a review file below; the app will not scrape the source website.")

    if source_platform in {"google_play", "apple_app_store"}:
        max_reviews = st.number_input(
            "Maximum reviews per selected feed"
            if source_platform == "google_play"
            else "Maximum reviews to collect",
            min_value=1,
            max_value=500,
            value=200,
            step=50,
            help=(
                "This limit applies separately to each selected Google Play feed; the scraper fetches pages of up to 200."
                if source_platform == "google_play"
                else "Apple App Store Connect supports pages of up to 200."
            ),
        )
        if source_platform == "google_play" and not selected_sources:
            st.caption("Select at least one review feed above.")
        if st.button(
            "Fetch recent reviews",
            disabled=not selected_sources,
            type="primary",
        ):
            outcomes = []
            for source in selected_sources:
                feed_name = (
                    play_feed_label(source["country"], source["language"])
                    if source_platform == "google_play"
                    else "Apple App Store"
                )
                started_at = db.utc_now()
                try:
                    with st.spinner(f"Collecting {feed_name} reviews…"):
                        if source_platform == "google_play":
                            reviews = fetch_play_store_reviews(
                                app_id=app_id,
                                country=source["country"],
                                language=source["language"],
                                limit=int(max_reviews),
                            )
                        else:
                            reviews = fetch_app_store_reviews(
                                app_id=app_id,
                                territory=apple_territory or None,
                                limit=int(max_reviews),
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
                except (PlayStoreCollectionError, AppStoreCollectionError) as exc:
                    db.record_refresh(
                        source["source_key"], started_at, 0, None, "failed", str(exc)
                    )
                    outcomes.append(
                        {"feed": feed_name, "count": 0, "status": "failed", "detail": str(exc)}
                    )
            if outcomes:
                st.session_state["last_fetch_result"] = {
                    "app_id": app_id,
                    "platform": source_platform,
                    "outcomes": outcomes,
                }
                st.rerun()
else:
    st.caption("Select a listing or add a source URL above to begin.")

if app_id:
    with st.expander("Import reviews from a CSV file"):
        st.caption(
            "The file needs review text (`content` or `review_text`). Star ratings (`score` or `rating`) "
            "are optional for Reddit and other sources without stars. Review ID and date columns "
            "are recommended for reliable refreshes."
        )
        csv_file = st.file_uploader(
            "Choose a reviews CSV", type=["csv"], key=f"review-csv-{source_platform}"
        )
        template = pd.DataFrame(
            columns=["review_id", "review_date", "rating", "review_text", "language"]
        ).to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            "Download a blank CSV template",
            data=template,
            file_name="review-import-template.csv",
            mime="text/csv",
            key=f"review-template-{source_platform}",
        )
        csv_country = COUNTRY_CODE
        if source_platform == "google_play":
            csv_feed_label = st.selectbox(
                "Google Play feed for this file",
                options=list(PLAY_STORE_FEEDS),
                key="csv-play-feed-v2",
            )
            csv_country, csv_language = PLAY_STORE_FEEDS[csv_feed_label]
        else:
            if source_platform in {"apple_app_store", "apple_csv"}:
                csv_language_options = [apple_territory.lower() or "all", "auto"]
            else:
                csv_language_options = ["auto", "en", "hi"]
            csv_language_names = {
                **{value: label for label, value in LANGUAGE_OPTIONS.items()},
                "auto": "Auto / unknown",
                "ind": "India territory",
                "usa": "United States territory",
                "all": "All territories",
            }
            csv_language = st.selectbox(
                "Language feed for this file",
                options=csv_language_options,
                format_func=lambda code: csv_language_names.get(code, code),
                key=f"csv-language-{source_platform}",
            )
            if source_platform in {"apple_app_store", "apple_csv"}:
                csv_country = apple_territory.lower() or COUNTRY_CODE

        if st.button("Import CSV", disabled=csv_file is None):
            try:
                csv_rows = pd.read_csv(csv_file).to_dict(orient="records")
                imported_reviews = normalize_reviews(
                    csv_rows,
                    fallback_language=csv_language,
                    allow_no_rating=source_platform in {"reddit_csv", "other_csv"},
                    rating_aliases=("rating", "stars")
                    if source_platform == "reddit_csv"
                    else ("score", "rating", "stars"),
                )
                if not imported_reviews:
                    st.error(
                        "I couldn't find usable reviews. Check that the CSV has a review-text column "
                        "and, for sources with stars, a rating column."
                    )
                else:
                    source_key = db.upsert_source(
                        app_id=app_id,
                        app_url=st.session_state.app_url,
                        country=csv_country,
                        language=csv_language,
                        device=source_device,
                    )
                    db.upsert_reviews(source_key, imported_reviews)
                    st.success(f"Imported {len(imported_reviews)} review rows.")
                    st.rerun()
            except Exception as exc:
                st.error(f"Couldn't read that CSV file: {exc}")

    all_reviews = db.get_reviews(app_id)
    st.divider()
    st.subheader("2. Review intelligence")
    if not all_reviews:
        st.info("No reviews are saved for this listing yet. Fetch reviews or import a CSV file.")
    else:
        unanalyzed = [row for row in all_reviews if not row.get("sentiment")]
        button_col, note_col = st.columns([1, 3])
        with button_col:
            analyze = st.button(
                f"Analyze {len(unanalyzed)} unanalyzed reviews",
                disabled=not unanalyzed,
            )
        with note_col:
            st.caption(
                "The first analysis downloads the local model. Review text is classified "
                "on this computer; the model is a candidate, not a ground-truth detector."
            )
        if analyze:
            try:
                with st.spinner(
                    f"Analyzing {len(unanalyzed)} reviews locally. The first run may take longer…"
                ):
                    output = classify_texts([row["review_text"] for row in unanalyzed])
                    for row, result in zip(unanalyzed, output):
                        db.save_sentiment(
                            row["source_key"],
                            row["review_id"],
                            result["sentiment"],
                            result["score"],
                            MODEL_NAME,
                        )
                st.success(f"Analyzed {len(output)} reviews locally.")
                st.rerun()
            except SentimentModelError as exc:
                st.error(str(exc))

        frame = pd.DataFrame(db.get_reviews(app_id))
        if not frame.empty:
            frame["rating"] = pd.to_numeric(frame["rating"], errors="coerce")
            frame["review_date_parsed"] = pd.to_datetime(
                frame["review_date"], errors="coerce", utc=True
            )
            if source_platform == "google_play":
                play_frame = frame[frame["device"] == "android"]
                if not play_frame.empty:
                    feed_counts: dict[tuple[str, str], int] = {}
                    for review in play_frame.to_dict(orient="records"):
                        for feed in review_feed_pairs(review):
                            feed_counts[feed] = feed_counts.get(feed, 0) + 1
                    feed_summary = ", ".join(
                        f"{play_feed_label(country, language)}: {count}"
                        for (country, language), count in sorted(feed_counts.items())
                    )
                    saved_feeds = set(feed_counts)
                    missing_english_feeds = [
                        label
                        for label, feed in PLAY_STORE_FEEDS.items()
                        if feed[1] == "en" and feed not in saved_feeds
                    ]
                    coverage_hint = (
                        "No saved reviews yet from: "
                        f"{', '.join(missing_english_feeds)}. Select these feeds above and fetch them."
                        if missing_english_feeds
                        else "This is still a sample of written reviews, not every review or rating on the Play Store."
                    )
                    st.warning(
                        f"Google Play sample: {len(play_frame)} unique saved written reviews ({feed_summary}). "
                        "Feed counts can overlap because a review may appear in several feeds. "
                        f"The analysis below describes only this sample. {coverage_hint}"
                    )
            sentiment_values = frame["sentiment"].dropna()
            analyzed_count = int(len(sentiment_values))
            total_count = int(len(frame))
            avg_rating = frame["rating"].mean()
            has_ratings = bool(frame["rating"].notna().any())
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Collected written reviews", f"{total_count:,}")
            if has_ratings:
                m2.metric("Avg. stars in sample", f"{avg_rating:.2f}" if pd.notna(avg_rating) else "—")
                m3.metric("Five-star in sample", int((frame["rating"] == 5).sum()))
                m4.metric("One-star in sample", int((frame["rating"] == 1).sum()))
                st.caption(
                    "Star distributions include written reviews that have a rating; they may not represent all submissions."
                )
            else:
                m2.metric("Analyzed reviews", f"{analyzed_count:,}")
                m3.metric("Positive text", int((frame["sentiment"] == "positive").sum()))
                m4.metric("Negative text", int((frame["sentiment"] == "negative").sum()))
                st.caption("This source has no star ratings; the dashboard shows text sentiment only.")

            if has_ratings:
                chart_col1, chart_col2 = st.columns(2)
                rating_container = chart_col1
                sentiment_container = chart_col2
            else:
                sentiment_container = st.container()
            if has_ratings:
                with rating_container:
                    rating_counts = (
                        frame["rating"].dropna().value_counts().reindex([1, 2, 3, 4, 5], fill_value=0)
                    )
                    rating_chart = pd.DataFrame(
                        {"Stars": rating_counts.index.astype(str), "Reviews": rating_counts.values}
                    )
                    st.plotly_chart(
                        px.bar(rating_chart, x="Stars", y="Reviews", title="Stars in collected reviews"),
                        use_container_width=True,
                    )
            with sentiment_container:
                if analyzed_count:
                    sentiment_chart = (
                        frame["sentiment"]
                        .dropna()
                        .value_counts()
                        .reindex(["positive", "neutral", "negative"], fill_value=0)
                        .rename_axis("Sentiment")
                        .reset_index(name="Reviews")
                    )
                    st.plotly_chart(
                        px.bar(
                            sentiment_chart,
                            x="Sentiment",
                            y="Reviews",
                            color="Sentiment",
                            title="Sentiment in review text",
                            color_discrete_map={
                                "positive": "#168a64",
                                "neutral": "#748094",
                                "negative": "#cf5360",
                            },
                        ),
                        use_container_width=True,
                    )
                else:
                    st.info("Run local sentiment analysis to show the text-sentiment chart.")

            analyzed_frame = frame[frame["sentiment"].notna()].copy()
            if not analyzed_frame.empty:
                analyzed_frame["week"] = (
                    analyzed_frame["review_date_parsed"]
                    .dt.to_period("W")
                    .dt.start_time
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

            st.subheader("Key phrases and themes")
            st.caption(
                "A caregiving-focused starter phrase library checks saved reviews locally, separately "
                "from the overall sentiment model. Counts are "
                "distinct reviews, not repeated word occurrences; a review may appear under several "
                "themes. Polarity and resolution are heuristic cues, so inspect the excerpts."
            )
            theme_summary, phrase_summary, theme_evidence = analyze_review_themes(
                frame.to_dict(orient="records")
            )
            if not theme_summary:
                st.info(
                    "No starter-library phrases matched this sample. This does not mean there are no "
                    "concerns; the phrase lists can be expanded in `review_intel/themes.py`."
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
                    "These are simple patterns for human inspection. They do not establish "
                    "that reviews are fake, coordinated, or deliberate."
                )
                st.dataframe(
                    pd.DataFrame(signals)[
                        ["date", "rating", "signal", "review_text", "review_id"]
                    ],
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.caption(
                    "No repeated-text, rating/text mismatch, or unusually large daily-volume "
                    "signals were found in the saved data."
                )

            st.subheader("Recent reviews")
            display = frame.sort_values(
                ["review_date_parsed", "collected_at"], ascending=False, na_position="last"
            )
            display["source_feed"] = display.apply(review_feed_names, axis=1)
            visible_columns = [
                "review_date",
                "source_feed",
                "rating",
                "sentiment",
                "sentiment_score",
                "review_text",
            ]
            if source_platform == "google_play":
                visible_columns.append("app_version")
            st.dataframe(
                display[visible_columns].rename(
                    columns={
                        "review_date": "Date",
                        "source_feed": "Review feed(s)",
                        "rating": "Stars",
                        "sentiment": "Text sentiment",
                        "sentiment_score": "Model confidence",
                        "review_text": "Review",
                        "app_version": "App version",
                    }
                ),
                use_container_width=True,
                hide_index=True,
            )
            render_download_button(frame, app_id)

    runs = db.get_refresh_runs(app_id)
    if runs:
        st.subheader("Refresh history")
        runs_frame = pd.DataFrame(runs)
        runs_frame["feed"] = runs_frame.apply(
            lambda row: (
                play_feed_label(row.get("country", COUNTRY_CODE), row.get("language", ""))
                if row.get("device") == "android"
                else f"Apple App Store ({row.get('language', '').upper()})"
                if row.get("device") == "apple_store"
                else "Google Business Profile CSV"
                if row.get("device") == "google_business"
                else "Reddit CSV"
                if row.get("device") == "reddit"
                else "Apple App Store CSV"
                if row.get("device") == "apple_store_csv"
                else "Imported CSV"
            ),
            axis=1,
        )
        st.dataframe(
            runs_frame[
                ["finished_at", "feed", "review_count", "status", "detail"]
            ].rename(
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

with st.expander("How to interpret this dashboard"):
    st.markdown(
        """
        - Sentiment describes the wording of a review, not the reviewer's intent.
        - A star/text mismatch can be sarcasm, a mixed experience, or a model error.
        - Repeated wording and volume spikes can have benign explanations, including campaigns or common templates.
        - Reviews are a sample of written reviews returned by collectors or included in uploaded CSV files; rating-only submissions are not included here.
        - Reddit and public Google Business Profile sources use CSV import in this app; it does not scrape those websites.
        - The local model card reports English, Hindi, and Hinglish support, but its published evaluation is not specific to these review sources.
        """
    )
