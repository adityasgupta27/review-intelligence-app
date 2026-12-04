from __future__ import annotations

import os
import time
from typing import Any, Callable
from urllib.parse import urlparse

import requests


class GoogleBusinessScraperError(RuntimeError):
    """A problem calling the configured Google Business scraper service."""


def validate_google_maps_url(value: str) -> str:
    raw = value.strip()
    try:
        parsed = urlparse(raw)
    except ValueError as exc:
        raise GoogleBusinessScraperError("Enter a valid Google Maps business URL.") from exc
    host = (parsed.hostname or "").lower()
    allowed = {"google.com", "www.google.com", "maps.google.com", "maps.app.goo.gl", "goo.gl"}
    if parsed.scheme not in {"http", "https"} or host not in allowed:
        raise GoogleBusinessScraperError(
            "Use a Google Maps business URL (google.com/maps or maps.app.goo.gl)."
        )
    return raw


def _review_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("en", "en-US", "en-GB"):
            text = value.get(key)
            if isinstance(text, str) and text.strip():
                return text.strip()
        for text in value.values():
            if isinstance(text, str) and text.strip():
                return text.strip()
    return ""


def normalize_business_reviews(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row.get("is_deleted"):
            continue
        review_text = _review_text(row.get("review_text") or row.get("description"))
        review_id = str(row.get("review_id") or "").strip()
        if not review_text or not review_id:
            continue
        try:
            rating_value = row.get("rating")
            rating = int(float(rating_value)) if rating_value is not None else None
            if rating is not None and not 1 <= rating <= 5:
                rating = None
        except (TypeError, ValueError):
            rating = None
        normalized[review_id] = {
            "review_id": review_id,
            "rating": rating,
            "review_text": review_text,
            "review_title": None,
            "review_date": row.get("review_date") or row.get("raw_date"),
            "language": "auto",
            "app_version": None,
        }
    return list(normalized.values())


class GoogleBusinessScraperClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        *,
        timeout: int = 30,
        poll_interval: float = 2,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = (base_url or os.getenv("GOOGLE_BUSINESS_API_URL", "")).strip().rstrip("/")
        self.api_key = api_key if api_key is not None else os.getenv("GOOGLE_BUSINESS_API_KEY", "")
        self.timeout = timeout
        self.poll_interval = poll_interval
        self.session = session or requests.Session()
        if not self.base_url:
            raise GoogleBusinessScraperError(
                "Google Business fetching is not configured. Set GOOGLE_BUSINESS_API_URL to the scraper service URL."
            )
        parsed = urlparse(self.base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise GoogleBusinessScraperError("GOOGLE_BUSINESS_API_URL must be an http(s) service URL.")

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        headers = dict(kwargs.pop("headers", {}))
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        try:
            response = self.session.request(
                method, f"{self.base_url}{path}", headers=headers, timeout=self.timeout, **kwargs
            )
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            detail = f" (HTTP {status})" if status else ""
            raise GoogleBusinessScraperError(
                f"Could not reach the Google Business scraper service{detail}. Check its URL, availability, and API key."
            ) from exc
        except ValueError as exc:
            raise GoogleBusinessScraperError("The Google Business scraper returned an invalid response.") from exc
        if not isinstance(data, dict):
            raise GoogleBusinessScraperError("The Google Business scraper returned an unexpected response.")
        return data

    def fetch_reviews(
        self,
        url: str,
        limit: int,
        *,
        on_progress: Callable[[str], None] | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        url = validate_google_maps_url(url)
        if limit < 1:
            raise GoogleBusinessScraperError("Choose at least one review to fetch.")
        job = self._request(
            "POST",
            "/scrape",
            json={
                "url": url,
                "max_reviews": int(limit),
                "sort_by": "newest",
                # Review Intelligence doesn't consume review photos. Skipping
                # this optional post-scrape download saves time without
                # changing which text reviews are collected.
                "download_images": False,
                # This app reads reviews through the API and persists them in
                # its own DB, so rewriting a second full CSV is redundant.
                "export_csv_after_scrape": False,
            },
        )
        job_id = str(job.get("job_id") or "")
        if not job_id:
            raise GoogleBusinessScraperError("The scraper did not return a job ID.")
        deadline = time.monotonic() + max(self.timeout, 30) * 20
        while time.monotonic() < deadline:
            status = self._request("GET", f"/jobs/{job_id}")
            state = str(status.get("status", "")).lower()
            if on_progress:
                on_progress(f"Google Business scraper: {state or 'checking job'}…")
            if state == "completed":
                break
            if state in {"failed", "cancelled"}:
                reason = status.get("error_message") or f"Scraper job {state}."
                raise GoogleBusinessScraperError(str(reason)[:500])
            time.sleep(self.poll_interval)
        else:
            raise GoogleBusinessScraperError("The Google Business scrape timed out. Check the scraper service and retry.")

        place_id = str(status.get("place_id") or "")
        if not place_id:
            raise GoogleBusinessScraperError("The completed scraper job did not identify a business place.")
        total = max(int(status.get("reviews_count") or 0), 0)
        wanted = min(limit, total) if total else limit
        rows: list[dict[str, Any]] = []
        while len(rows) < wanted:
            page_size = min(1000, wanted - len(rows))
            page = self._request(
                "GET", f"/reviews/{place_id}", params={"limit": page_size, "offset": len(rows)}
            )
            batch = page.get("reviews")
            if not isinstance(batch, list) or not batch:
                break
            rows.extend(row for row in batch if isinstance(row, dict))
        reviews = normalize_business_reviews(rows)
        return reviews[:limit], {
            "place_id": place_id,
            "reported_reviews": total,
            "warning": status.get("warning"),
            "job_id": job_id,
        }
