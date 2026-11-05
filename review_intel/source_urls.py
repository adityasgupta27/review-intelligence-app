from __future__ import annotations

import hashlib
import re
from urllib.parse import urlparse, urlunparse


def parse_app_store_url(value: str) -> tuple[str | None, str, str]:
    raw = value.strip()
    if not raw:
        return None, "", "Paste an Apple App Store URL or numeric app ID."
    if raw.isdigit():
        return raw, f"https://apps.apple.com/app/id{raw}", ""
    try:
        parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    except ValueError:
        return None, "", "That does not look like a valid App Store URL."
    if (parsed.hostname or "").lower() not in {"apps.apple.com", "www.apps.apple.com"}:
        return None, "", "Use a public App Store listing URL from apps.apple.com."
    match = re.search(r"(?:^|/)id(\d+)(?:$|/)", parsed.path)
    if not match:
        return None, "", "I couldn't find the numeric app ID in that App Store URL."
    return match.group(1), urlunparse(("https", parsed.netloc.lower(), parsed.path, "", "", "")), ""


def parse_reddit_url(value: str) -> tuple[str | None, str, str]:
    raw = value.strip()
    if not raw:
        return None, "", "Paste a Reddit post or subreddit URL."
    try:
        parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    except ValueError:
        return None, "", "That does not look like a valid Reddit URL."
    host = (parsed.hostname or "").lower()
    if host not in {"reddit.com", "www.reddit.com", "old.reddit.com", "redd.it"}:
        return None, "", "Use a URL from reddit.com or redd.it."
    if parsed.path in {"", "/"}:
        return None, "", "Use a subreddit or post URL, not the Reddit home page."
    canonical_host = "redd.it" if host == "redd.it" else "www.reddit.com"
    canonical = urlunparse(("https", canonical_host, parsed.path.rstrip("/"), "", "", ""))
    stable_id = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]
    return f"reddit:{stable_id}", canonical, ""


def parse_csv_source_url(value: str) -> tuple[str | None, str, str]:
    raw = value.strip()
    if not raw:
        return None, "", "Paste the listing or discussion URL that your CSV came from."
    try:
        parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    except ValueError:
        return None, "", "That does not look like a valid URL."
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None, "", "Use a complete public web URL."
    canonical = urlunparse(("https", parsed.netloc.lower(), parsed.path.rstrip("/"), "", parsed.query, ""))
    stable_id = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]
    return f"csv:{stable_id}", canonical, ""
