from __future__ import annotations

from collections.abc import Iterable
import hashlib
from typing import Any
import re
from urllib.parse import parse_qs, parse_qsl, urlencode, urlparse, urlunparse

from .keywords import count_curated_keywords
from .google_business import GoogleBusinessScraperError, validate_google_maps_url


def parse_comparison_entries(raw_text: str) -> tuple[list[dict[str, str]], list[str]]:
    """Parse one Play Store URL per line, optionally prefixed with ``Label |``."""
    entries: list[dict[str, str]] = []
    errors: list[str] = []
    seen_ids: set[str] = set()
    seen_labels: set[str] = set()
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]

    for line_number, line in enumerate(lines, start=1):
        if "|" in line:
            label, _, url = line.partition("|")
            label = label.strip()
            url = url.strip()
        else:
            label = ""
            url = line
        try:
            parsed = urlparse(url)
        except ValueError:
            errors.append(f"Line {line_number}: that URL is not valid.")
            continue
        host = (parsed.hostname or "").lower()
        app_id = parse_qs(parsed.query).get("id", [None])[0]
        if host not in {"play.google.com", "www.play.google.com"} or not parsed.path.startswith(
            "/store/apps/details"
        ):
            errors.append(f"Line {line_number}: use a Google Play app listing URL.")
            continue
        if not app_id or not re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+", app_id):
            errors.append(f"Line {line_number}: the URL needs a valid app package ID in its id parameter.")
            continue
        if app_id in seen_ids:
            errors.append(f"Line {line_number}: {app_id} is listed more than once.")
            continue
        company_label = label or app_id
        if company_label.casefold() in seen_labels:
            errors.append(f"Line {line_number}: company label '{company_label}' is used more than once.")
            continue
        seen_ids.add(app_id)
        seen_labels.add(company_label.casefold())
        entries.append({"label": company_label, "app_id": app_id, "app_url": url})

    if not errors and len(entries) < 2:
        errors.append("Enter at least two different Play Store app URLs to compare.")
    return entries, errors


def parse_google_business_comparison_entries(
    raw_text: str,
) -> tuple[list[dict[str, str]], list[str]]:
    """Parse labeled Google Maps business URLs into stable local source IDs."""
    entries: list[dict[str, str]] = []
    errors: list[str] = []
    seen_urls: set[str] = set()
    seen_labels: set[str] = set()
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    ignored_query_keys = {"entry", "g_ep", "hl", "gl", "authuser", "utm_source", "utm_medium", "utm_campaign"}

    for line_number, line in enumerate(lines, start=1):
        if "|" in line:
            label, _, url = line.partition("|")
            label, url = label.strip(), url.strip()
        else:
            label, url = "", line
        try:
            url = validate_google_maps_url(url)
            parsed = urlparse(url)
        except (ValueError, GoogleBusinessScraperError) as exc:
            errors.append(f"Line {line_number}: {exc or 'use a Google Maps business URL.'}")
            continue

        query = urlencode(
            [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True)
             if key.lower() not in ignored_query_keys and not key.lower().startswith("utm_")]
        )
        canonical_url = urlunparse(
            ("https", (parsed.hostname or "").lower(), parsed.path.rstrip("/") or "/", "", query, "")
        )
        if canonical_url in seen_urls:
            errors.append(f"Line {line_number}: this Google Maps listing is included more than once.")
            continue

        company_label = label or f"Profile {line_number}"
        if company_label.casefold() in seen_labels:
            errors.append(f"Line {line_number}: profile label '{company_label}' is used more than once.")
            continue
        # Match the stable ID used by the single-profile URL flow so the
        # comparison reuses reviews already saved for an identical URL.
        app_id = "gbp-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:20]
        seen_urls.add(canonical_url)
        seen_labels.add(company_label.casefold())
        entries.append({"label": company_label, "app_id": app_id, "app_url": url})

    if not errors and len(entries) < 2:
        errors.append("Enter at least two different Google Maps business URLs to compare.")
    return entries, errors


def _distinct_written_reviews(reviews: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    distinct: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for review in reviews:
        text = str(review.get("review_text") or "").strip()
        if not text:
            continue
        review_id = review.get("review_id")
        if review_id is not None and str(review_id).strip():
            identity = ("id", str(review_id))
        else:
            identity = (
                "content",
                "|".join(
                    (
                        text.casefold(),
                        str(review.get("rating") or ""),
                        str(review.get("review_date") or ""),
                    )
                ),
            )
        if identity in seen:
            continue
        seen.add(identity)
        distinct.append(review)
    return distinct


def build_company_summary(
    *,
    label: str,
    app_id: str,
    app_url: str,
    reviews: Iterable[dict[str, Any]],
    store_metrics: dict[str, Any] | None,
) -> dict[str, Any]:
    """Combine deduplicated written-review sentiment with listing-wide rating stats."""
    unique_reviews = _distinct_written_reviews(reviews)
    sentiments = {"positive": 0, "neutral": 0, "negative": 0}
    for review in unique_reviews:
        sentiment = str(review.get("sentiment") or "").lower()
        if sentiment in sentiments:
            sentiments[sentiment] += 1

    raw_histogram = (store_metrics or {}).get("histogram") or []
    histogram: list[int] = []
    for value in raw_histogram[:5]:
        try:
            histogram.append(max(0, int(value or 0)))
        except (TypeError, ValueError, OverflowError):
            histogram.append(0)
    histogram.extend([0] * (5 - len(histogram)))

    return {
        "company": label,
        "app_id": app_id,
        "app_url": app_url,
        "written_reviews": len(unique_reviews),
        "positive_reviews": sentiments["positive"],
        "neutral_reviews": sentiments["neutral"],
        "negative_reviews": sentiments["negative"],
        "average_rating": (store_metrics or {}).get("average_rating"),
        "rating_count": (store_metrics or {}).get("rating_count"),
        "installs_display": (store_metrics or {}).get("installs_display"),
        "histogram": histogram,
    }


def build_google_business_company_summary(
    *,
    label: str,
    app_id: str,
    app_url: str,
    reviews: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """Summarize Google Business ratings from collected written reviews only."""
    unique_reviews = _distinct_written_reviews(reviews)
    sentiments = {"positive": 0, "neutral": 0, "negative": 0}
    ratings: list[int] = []
    for review in unique_reviews:
        sentiment = str(review.get("sentiment") or "").lower()
        if sentiment in sentiments:
            sentiments[sentiment] += 1
        try:
            rating = int(float(review.get("rating")))
        except (TypeError, ValueError, OverflowError):
            continue
        if 1 <= rating <= 5:
            ratings.append(rating)
    histogram = [ratings.count(star) for star in range(1, 6)]
    return {
        "company": label,
        "app_id": app_id,
        "app_url": app_url,
        "written_reviews": len(unique_reviews),
        "positive_reviews": sentiments["positive"],
        "neutral_reviews": sentiments["neutral"],
        "negative_reviews": sentiments["negative"],
        "average_rating": sum(ratings) / len(ratings) if ratings else None,
        "rating_count": len(ratings),
        "installs_display": None,
        "histogram": histogram,
    }


def build_keyword_comparison_rows(
    companies: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return one keyword/URL row with its distinct matching-review count."""
    if not companies:
        return []

    counts_by_company: list[dict[tuple[str, str], dict[str, Any]]] = []
    all_keys: list[tuple[str, str]] = []
    for company in companies:
        counts = count_curated_keywords(company.get("reviews", []))
        lookup = {
            (row["category"], row["keyword"]): row
            for row in counts
        }
        counts_by_company.append(lookup)
        if not all_keys:
            all_keys = list(lookup)

    rows: list[dict[str, Any]] = []
    for category, keyword in all_keys:
        for company, lookup in zip(companies, counts_by_company):
            count = lookup.get((category, keyword), {}).get("reviews", 0)
            rows.append(
                {
                    "category": category,
                    "keyword": keyword,
                    "company": company["label"],
                    "app_id": company["app_id"],
                    "url": company["app_url"],
                    "reviews": count,
                }
            )
    return rows
