from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import jwt
import requests

from .play_store import normalize_reviews


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SECRET_DIR = PROJECT_ROOT / "data" / "secrets"
SETTINGS_PATH = SECRET_DIR / "app_store_connect.json"
PRIVATE_KEY_PATH = SECRET_DIR / "app_store_connect.p8"
API_ROOT = "https://api.appstoreconnect.apple.com/v1"


class AppStoreCollectionError(RuntimeError):
    """A user-facing issue while reading App Store Connect customer reviews."""


def load_settings() -> dict[str, str]:
    if not SETTINGS_PATH.exists():
        return {}
    try:
        values = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {
        "issuer_id": str(values.get("issuer_id", "")),
        "key_id": str(values.get("key_id", "")),
    }


def save_settings(issuer_id: str, key_id: str, private_key: bytes | None = None) -> None:
    issuer_id = issuer_id.strip()
    key_id = key_id.strip()
    if not issuer_id or not key_id:
        raise AppStoreCollectionError("Enter the App Store Connect Issuer ID and Key ID.")
    if private_key is not None:
        if b"-----BEGIN PRIVATE KEY-----" not in private_key:
            raise AppStoreCollectionError("The uploaded file does not look like an App Store Connect .p8 key.")
        SECRET_DIR.mkdir(parents=True, exist_ok=True)
        PRIVATE_KEY_PATH.write_bytes(private_key)
    if not PRIVATE_KEY_PATH.exists():
        raise AppStoreCollectionError("Upload the .p8 private key file for this API key.")
    SECRET_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(
        json.dumps({"issuer_id": issuer_id, "key_id": key_id}, indent=2),
        encoding="utf-8",
    )


def delete_settings() -> None:
    for path in (SETTINGS_PATH, PRIVATE_KEY_PATH):
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise AppStoreCollectionError(f"Could not remove the saved App Store key: {exc}") from exc


def _make_token(issuer_id: str, key_id: str) -> str:
    try:
        private_key = PRIVATE_KEY_PATH.read_bytes()
        return jwt.encode(
            {
                "iss": issuer_id,
                "iat": int(time.time()),
                "exp": int(time.time()) + 15 * 60,
                "aud": "appstoreconnect-v1",
            },
            private_key,
            algorithm="ES256",
            headers={"kid": key_id, "typ": "JWT"},
        )
    except (OSError, ValueError, jwt.PyJWTError) as exc:
        raise AppStoreCollectionError(
            "Could not create an App Store Connect login token. Check that the Issuer ID, Key ID, and .p8 key match."
        ) from exc


def fetch_reviews(
    app_id: str,
    territory: str | None = "IND",
    limit: int = 200,
) -> list[dict[str, Any]]:
    if not app_id.isdigit():
        raise AppStoreCollectionError("Use the numeric app ID from the App Store listing URL.")
    if not 1 <= limit <= 500:
        raise AppStoreCollectionError("Choose between 1 and 500 reviews.")
    settings = load_settings()
    issuer_id = settings.get("issuer_id", "")
    key_id = settings.get("key_id", "")
    if not issuer_id or not key_id or not PRIVATE_KEY_PATH.exists():
        raise AppStoreCollectionError(
            "Save your App Store Connect API Issuer ID, Key ID, and .p8 private key first."
        )

    token = _make_token(issuer_id, key_id)
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    url = f"{API_ROOT}/apps/{app_id}/customerReviews"
    params: dict[str, Any] = {"limit": min(200, limit), "sort": "-createdDate"}
    if territory:
        params["filter[territory]"] = territory

    rows: list[dict[str, Any]] = []
    try:
        while url and len(rows) < limit:
            response = requests.get(url, headers=headers, params=params, timeout=30)
            if response.status_code >= 400:
                detail = response.text[:300]
                if response.status_code in {401, 403}:
                    detail = "Confirm API access, key permissions, and that this app belongs to your App Store Connect account."
                raise AppStoreCollectionError(
                    f"App Store Connect returned HTTP {response.status_code}. {detail}"
                )
            payload = response.json()
            for item in payload.get("data", []):
                attributes = item.get("attributes", {})
                rows.append(
                    {
                        "review_id": item.get("id"),
                        "rating": attributes.get("rating"),
                        "title": attributes.get("title"),
                        "content": attributes.get("body"),
                        "at": attributes.get("createdDate"),
                        "language": attributes.get("territory") or "auto",
                    }
                )
                if len(rows) >= limit:
                    break
            next_url = payload.get("links", {}).get("next")
            if not next_url or len(rows) >= limit:
                break
            parsed_next = urlparse(next_url)
            if parsed_next.scheme != "https" or parsed_next.netloc != "api.appstoreconnect.apple.com":
                raise AppStoreCollectionError("Apple returned an unexpected page link; pagination stopped.")
            url = next_url
            params = {}
    except AppStoreCollectionError:
        raise
    except (requests.RequestException, ValueError, KeyError) as exc:
        raise AppStoreCollectionError(
            f"Could not retrieve App Store reviews. Check your connection and API setup. Details: {str(exc)[:240]}"
        ) from exc

    return normalize_reviews(rows, fallback_language="auto")
