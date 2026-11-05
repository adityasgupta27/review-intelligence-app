from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any


def _normalized_text(text: str) -> str:
    return re.sub(r"\W+", " ", str(text).lower(), flags=re.UNICODE).strip()


def find_anomaly_signals(reviews: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return review patterns for human inspection, not fraud decisions."""
    flags: list[dict[str, Any]] = []
    duplicate_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_day: Counter[str] = Counter()

    for review in reviews:
        text = _normalized_text(review.get("review_text", ""))
        if len(text) >= 12:
            duplicate_groups[text].append(review)
        review_date = str(review.get("review_date") or "")[:10]
        if review_date:
            by_day[review_date] += 1

        rating = review.get("rating")
        sentiment = review.get("sentiment")
        mismatch = rating is not None and (
            (rating >= 4 and sentiment == "negative")
            or (rating <= 2 and sentiment == "positive")
        )
        if mismatch:
            flags.append(
                {
                    "date": review_date,
                    "rating": rating,
                    "signal": "Star rating and text sentiment differ",
                    "review_text": review.get("review_text", ""),
                    "review_id": review.get("review_id"),
                }
            )

    for texts in duplicate_groups.values():
        if len(texts) < 2:
            continue
        for review in texts:
            flags.append(
                {
                    "date": str(review.get("review_date") or "")[:10],
                    "rating": review.get("rating"),
                    "signal": f"Repeated text ({len(texts)} matching reviews)",
                    "review_text": review.get("review_text", ""),
                    "review_id": review.get("review_id"),
                }
            )

    if len(by_day) >= 4:
        daily_values = sorted(by_day.values())
        midpoint = len(daily_values) // 2
        median = (
            daily_values[midpoint]
            if len(daily_values) % 2
            else (daily_values[midpoint - 1] + daily_values[midpoint]) / 2
        )
        threshold = max(8, median * 3)
        for day, count in by_day.items():
            if count >= threshold:
                flags.append(
                    {
                        "date": day,
                        "rating": None,
                        "signal": f"Review volume spike ({count} reviews on this date)",
                        "review_text": "",
                        "review_id": "",
                    }
                )

    return sorted(flags, key=lambda row: row.get("date", ""), reverse=True)
