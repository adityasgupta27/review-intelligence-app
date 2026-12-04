from __future__ import annotations

import hashlib
from datetime import date, datetime
from typing import Any

from google_play_scraper import Sort, app as scrape_app, reviews as scrape_reviews


class ReviewCollectionError(RuntimeError):
    """A user-facing error while collecting public Play Store reviews."""


def _rating(value: Any) -> int | None:
    named_ratings = {
        "ONE": 1,
        "TWO": 2,
        "THREE": 3,
        "FOUR": 4,
        "FIVE": 5,
        "STAR_RATING_ONE": 1,
        "STAR_RATING_TWO": 2,
        "STAR_RATING_THREE": 3,
        "STAR_RATING_FOUR": 4,
        "STAR_RATING_FIVE": 5,
    }
    if isinstance(value, str) and value.strip().upper() in named_ratings:
        return named_ratings[value.strip().upper()]
    try:
        parsed = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if 1 <= parsed <= 5 else None


def _date_text(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if value is None:
        return None
    text = str(value).strip()
    return text[:32] if text else None


def normalize_reviews(
    rows: list[dict[str, Any]],
    fallback_language: str,
    allow_no_rating: bool = False,
    rating_aliases: tuple[str, ...] = ("score", "rating", "stars"),
) -> list[dict[str, Any]]:
    """Normalize scraper or CSV rows to the app's storage format."""
    normalized_by_id: dict[str, dict[str, Any]] = {}

    for row in rows:
        rating = _rating(
            next(
                (
                    row.get(name)
                    for name in rating_aliases
                    if row.get(name) is not None
                ),
                None,
            )
        )
        text_value = next(
            (
                row.get(name)
                for name in (
                    "content",
                    "review_text",
                    "text_en",
                    "body",
                    "text",
                    "comment",
                    "review",
                )
                if isinstance(row.get(name), str) and row.get(name).strip()
            ),
            "",
        )
        if (rating is None and not allow_no_rating) or not text_value:
            continue

        review_date = _date_text(
            next(
                (
                    row.get(name)
                    for name in ("at", "review_date", "date", "created_at")
                    if row.get(name) is not None
                ),
                None,
            )
        )
        review_id = next(
            (
                row.get(name)
                for name in ("reviewId", "review_id", "id")
                if row.get(name) is not None and str(row.get(name)).strip()
            ),
            None,
        )
        if review_id is None:
            stable = f"{rating if rating is not None else 'no-rating'}|{review_date or ''}|{text_value.strip()}"
            review_id = hashlib.sha256(stable.encode("utf-8")).hexdigest()[:24]

        language = row.get("language") or row.get("lang") or fallback_language
        normalized_by_id[str(review_id)] = {
            "review_id": str(review_id),
            "rating": rating,
            "review_text": text_value.strip(),
            "review_title": row.get("title") or row.get("review_title"),
            "review_date": review_date,
            "language": str(language),
            "app_version": (
                row.get("appVersion")
                or row.get("app_version")
                or row.get("reviewCreatedVersion")
            ),
        }

    return list(normalized_by_id.values())


def fetch_reviews(
    app_id: str,
    country: str,
    language: str,
    limit: int = 200,
) -> list[dict[str, Any]]:
    if not 1 <= limit <= 500:
        raise ReviewCollectionError("Choose between 1 and 500 reviews per language.")

    try:
        rows, _continuation_token = scrape_reviews(
            app_id,
            lang=language,
            country=country,
            sort=Sort.NEWEST,
            count=limit,
        )
    except Exception as exc:
        raise ReviewCollectionError(
            "The free Google Play collector could not retrieve reviews. Google may "
            "have changed the store or temporarily limited requests. Try again later. "
            f"Details: {str(exc)[:300]}"
        ) from exc

    return normalize_reviews(rows, fallback_language=language)


def fetch_app_metrics(
    app_id: str,
    country: str = "in",
    language: str = "en",
) -> dict[str, Any]:
    """Fetch listing-wide Play Store ratings and the public install range."""
    try:
        details = scrape_app(app_id, lang=language, country=country)
    except Exception as exc:
        raise ReviewCollectionError(
            "The Google Play listing summary could not be retrieved. Review collection can still continue. "
            f"Details: {str(exc)[:300]}"
        ) from exc

    raw_histogram = details.get("histogram") or []
    histogram = []
    for value in raw_histogram[:5]:
        try:
            histogram.append(int(value or 0))
        except (TypeError, ValueError, OverflowError):
            histogram.append(0)
    histogram.extend([0] * (5 - len(histogram)))
    try:
        average_rating = float(details["score"]) if details.get("score") is not None else None
    except (TypeError, ValueError, OverflowError):
        average_rating = None
    try:
        rating_count = int(details["ratings"]) if details.get("ratings") is not None else None
    except (TypeError, ValueError, OverflowError):
        rating_count = None

    return {
        "average_rating": average_rating,
        "rating_count": rating_count,
        "installs_display": str(details.get("installs") or "") or None,
        "histogram": histogram,
    }
