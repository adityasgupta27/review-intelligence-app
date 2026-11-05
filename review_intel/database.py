from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE = PROJECT_ROOT / "data" / "review_intelligence.sqlite3"


def _connect(database_path: Path | str = DEFAULT_DATABASE) -> sqlite3.Connection:
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def initialize_database(database_path: Path | str = DEFAULT_DATABASE) -> None:
    with _connect(database_path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS sources (
                source_key TEXT PRIMARY KEY,
                app_id TEXT NOT NULL,
                app_url TEXT NOT NULL,
                country TEXT NOT NULL,
                language TEXT NOT NULL,
                device TEXT NOT NULL DEFAULT 'android',
                tracking_started_at TEXT NOT NULL,
                last_synced_at TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS reviews (
                source_key TEXT NOT NULL,
                review_id TEXT NOT NULL,
                rating INTEGER,
                review_text TEXT NOT NULL,
                review_title TEXT,
                review_date TEXT,
                language TEXT,
                app_version TEXT,
                sentiment TEXT,
                sentiment_score REAL,
                sentiment_model TEXT,
                collected_at TEXT NOT NULL,
                PRIMARY KEY (source_key, review_id),
                FOREIGN KEY (source_key) REFERENCES sources(source_key)
                    ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_reviews_date
                ON reviews(review_date);
            CREATE INDEX IF NOT EXISTS idx_sources_app
                ON sources(app_id);

            CREATE TABLE IF NOT EXISTS refresh_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_key TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL,
                review_count INTEGER NOT NULL,
                credits_used REAL,
                status TEXT NOT NULL,
                detail TEXT,
                FOREIGN KEY (source_key) REFERENCES sources(source_key)
                    ON DELETE CASCADE
            );
            """
        )
        review_columns = connection.execute("PRAGMA table_info(reviews)").fetchall()
        rating_column = next((column for column in review_columns if column["name"] == "rating"), None)
        if rating_column and rating_column["notnull"]:
            connection.execute("BEGIN")
            connection.execute("ALTER TABLE reviews RENAME TO reviews_before_optional_rating")
            connection.execute(
                """
                CREATE TABLE reviews (
                    source_key TEXT NOT NULL,
                    review_id TEXT NOT NULL,
                    rating INTEGER,
                    review_text TEXT NOT NULL,
                    review_title TEXT,
                    review_date TEXT,
                    language TEXT,
                    app_version TEXT,
                    sentiment TEXT,
                    sentiment_score REAL,
                    sentiment_model TEXT,
                    collected_at TEXT NOT NULL,
                    PRIMARY KEY (source_key, review_id),
                    FOREIGN KEY (source_key) REFERENCES sources(source_key)
                        ON DELETE CASCADE
                )
                """
            )
            connection.execute(
                """
                INSERT INTO reviews (
                    source_key, review_id, rating, review_text, review_title,
                    review_date, language, app_version, sentiment, sentiment_score,
                    sentiment_model, collected_at
                )
                SELECT source_key, review_id, rating, review_text, review_title,
                       review_date, language, app_version, sentiment, sentiment_score,
                       sentiment_model, collected_at
                FROM reviews_before_optional_rating
                """
            )
            connection.execute("DROP TABLE reviews_before_optional_rating")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_reviews_date ON reviews(review_date)"
            )
            connection.commit()

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS review_feed_memberships (
                source_key TEXT NOT NULL,
                review_id TEXT NOT NULL,
                first_seen_at TEXT NOT NULL,
                PRIMARY KEY (source_key, review_id),
                FOREIGN KEY (source_key) REFERENCES sources(source_key)
                    ON DELETE CASCADE
            )
            """
        )
        # Preserve which storefront/language feeds returned each review when
        # older per-feed copies are collapsed into one app-level review row.
        connection.execute(
            """
            INSERT OR IGNORE INTO review_feed_memberships (
                source_key, review_id, first_seen_at
            )
            SELECT source_key, review_id, collected_at FROM reviews
            """
        )

        # Google Play can return the same stable review ID from multiple
        # storefront/language feeds. Keep one canonical record per app while
        # retaining the feed associations above. Process only Android reviews;
        # CSV sources may use generated IDs that are not globally unique.
        duplicate_rows = connection.execute(
            """
            SELECT r.source_key, r.review_id, s.app_id, r.rating, r.review_text,
                   r.sentiment, r.sentiment_score, r.sentiment_model, r.collected_at
            FROM reviews AS r
            JOIN sources AS s ON s.source_key = r.source_key
            WHERE s.device = 'android'
            ORDER BY s.app_id, r.review_id, r.collected_at DESC, r.source_key
            """
        ).fetchall()
        duplicates_by_identity: dict[tuple[str, str], list[sqlite3.Row]] = {}
        for row in duplicate_rows:
            identity = (row["app_id"], row["review_id"])
            duplicates_by_identity.setdefault(identity, []).append(row)

        for rows in duplicates_by_identity.values():
            if len(rows) < 2:
                continue
            keeper = rows[0]
            # If identical copies were analyzed on an older run, carry that
            # result onto the canonical copy before deleting the duplicates.
            analyzed_copy = next(
                (
                    row
                    for row in rows[1:]
                    if row["sentiment"]
                    and row["rating"] == keeper["rating"]
                    and row["review_text"] == keeper["review_text"]
                ),
                None,
            )
            if not keeper["sentiment"] and analyzed_copy:
                connection.execute(
                    """
                    UPDATE reviews
                    SET sentiment = ?, sentiment_score = ?, sentiment_model = ?
                    WHERE source_key = ? AND review_id = ?
                    """,
                    (
                        analyzed_copy["sentiment"],
                        analyzed_copy["sentiment_score"],
                        analyzed_copy["sentiment_model"],
                        keeper["source_key"],
                        keeper["review_id"],
                    ),
                )
            for duplicate in rows[1:]:
                connection.execute(
                    "DELETE FROM reviews WHERE source_key = ? AND review_id = ?",
                    (duplicate["source_key"], duplicate["review_id"]),
                )


def source_key(app_id: str, country: str, language: str, device: str = "android") -> str:
    return f"{app_id}|{country.lower()}|{language.lower()}|{device.lower()}"


def upsert_source(
    app_id: str,
    app_url: str,
    country: str,
    language: str,
    tracking_started_at: str | None = None,
    database_path: Path | str = DEFAULT_DATABASE,
    device: str = "android",
) -> str:
    key = source_key(app_id, country, language, device)
    now = utc_now()
    started = tracking_started_at or now
    with _connect(database_path) as connection:
        connection.execute(
            """
            INSERT INTO sources (
                source_key, app_id, app_url, country, language, device,
                tracking_started_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_key) DO UPDATE SET
                app_url = excluded.app_url
            """,
            (key, app_id, app_url, country.lower(), language.lower(), device.lower(), started, now),
        )
    return key


def get_sources(
    app_id: str | None = None,
    database_path: Path | str = DEFAULT_DATABASE,
) -> list[dict[str, Any]]:
    with _connect(database_path) as connection:
        if app_id:
            rows = connection.execute(
                "SELECT * FROM sources WHERE app_id = ? ORDER BY language",
                (app_id,),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM sources ORDER BY created_at DESC"
            ).fetchall()
    return [dict(row) for row in rows]


def get_reviews(
    app_id: str,
    database_path: Path | str = DEFAULT_DATABASE,
) -> list[dict[str, Any]]:
    with _connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT r.*, s.app_id, s.country, s.language AS source_language,
                   s.device, s.app_url,
                   (
                       SELECT GROUP_CONCAT(feed_labels.feed, ',')
                       FROM (
                           SELECT DISTINCT feed_source.country || '|' || feed_source.language AS feed
                           FROM review_feed_memberships AS membership
                           JOIN sources AS feed_source
                               ON feed_source.source_key = membership.source_key
                           WHERE membership.review_id = r.review_id
                             AND feed_source.app_id = s.app_id
                             AND feed_source.device = s.device
                       ) AS feed_labels
                   ) AS source_feeds
            FROM reviews AS r
            JOIN sources AS s ON s.source_key = r.source_key
            WHERE s.app_id = ?
            ORDER BY r.review_date DESC, r.collected_at DESC
            """,
            (app_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def upsert_reviews(
    key: str,
    reviews: list[dict[str, Any]],
    database_path: Path | str = DEFAULT_DATABASE,
) -> int:
    now = utc_now()
    values = [
        (
            str(review["review_id"]),
            int(review["rating"]) if review.get("rating") is not None else None,
            str(review["review_text"]),
            review.get("review_title"),
            review.get("review_date"),
            review.get("language"),
            review.get("app_version"),
            now,
        )
        for review in reviews
        if review.get("review_id") and review.get("review_text")
    ]
    if not values:
        return 0

    with _connect(database_path) as connection:
        source = connection.execute(
            "SELECT app_id, device FROM sources WHERE source_key = ?",
            (key,),
        ).fetchone()
        is_play_store = bool(source and source["device"] == "android")
        changed_reviews = 0
        for (
            review_id,
            rating,
            review_text,
            review_title,
            review_date,
            language,
            app_version,
            collected_at,
        ) in values:
            storage_key = key
            if is_play_store:
                existing = connection.execute(
                    """
                    SELECT r.source_key
                    FROM reviews AS r
                    JOIN sources AS s ON s.source_key = r.source_key
                    WHERE s.app_id = ? AND s.device = 'android' AND r.review_id = ?
                    ORDER BY r.collected_at DESC, r.source_key
                    LIMIT 1
                    """,
                    (source["app_id"], review_id),
                ).fetchone()
                if existing:
                    storage_key = existing["source_key"]

            before_review = connection.total_changes
            connection.execute(
                """
                INSERT INTO reviews (
                    source_key, review_id, rating, review_text, review_title,
                    review_date, language, app_version, collected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_key, review_id) DO UPDATE SET
                    rating = excluded.rating,
                    review_text = excluded.review_text,
                    review_title = excluded.review_title,
                    review_date = excluded.review_date,
                    language = excluded.language,
                    app_version = excluded.app_version,
                    sentiment = CASE
                        WHEN reviews.rating != excluded.rating
                          OR reviews.review_text != excluded.review_text
                        THEN NULL ELSE reviews.sentiment END,
                    sentiment_score = CASE
                        WHEN reviews.rating != excluded.rating
                          OR reviews.review_text != excluded.review_text
                        THEN NULL ELSE reviews.sentiment_score END,
                    sentiment_model = CASE
                        WHEN reviews.rating != excluded.rating
                          OR reviews.review_text != excluded.review_text
                        THEN NULL ELSE reviews.sentiment_model END,
                    collected_at = excluded.collected_at
                """,
                (
                    storage_key,
                    review_id,
                    rating,
                    review_text,
                    review_title,
                    review_date,
                    language,
                    app_version,
                    collected_at,
                ),
            )
            changed_reviews += connection.total_changes - before_review
            connection.execute(
                """
                INSERT OR IGNORE INTO review_feed_memberships (
                    source_key, review_id, first_seen_at
                ) VALUES (?, ?, ?)
                """,
                (key, review_id, collected_at),
            )
    return changed_reviews


def save_sentiment(
    key: str,
    review_id: str,
    sentiment: str,
    score: float,
    model_name: str,
    database_path: Path | str = DEFAULT_DATABASE,
) -> None:
    with _connect(database_path) as connection:
        connection.execute(
            """
            UPDATE reviews
            SET sentiment = ?, sentiment_score = ?, sentiment_model = ?
            WHERE source_key = ? AND review_id = ?
            """,
            (sentiment, score, model_name, key, review_id),
        )


def mark_source_synced(
    key: str,
    synced_at: str | None = None,
    database_path: Path | str = DEFAULT_DATABASE,
) -> None:
    with _connect(database_path) as connection:
        connection.execute(
            "UPDATE sources SET last_synced_at = ? WHERE source_key = ?",
            (synced_at or utc_now(), key),
        )


def record_refresh(
    key: str,
    started_at: str,
    review_count: int,
    credits_used: float | None,
    status: str,
    detail: str = "",
    database_path: Path | str = DEFAULT_DATABASE,
) -> None:
    with _connect(database_path) as connection:
        connection.execute(
            """
            INSERT INTO refresh_runs (
                source_key, started_at, finished_at, review_count,
                credits_used, status, detail
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                key,
                started_at,
                utc_now(),
                review_count,
                credits_used,
                status,
                detail[:500],
            ),
        )


def get_refresh_runs(
    app_id: str,
    limit: int = 20,
    database_path: Path | str = DEFAULT_DATABASE,
) -> list[dict[str, Any]]:
    with _connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT rr.*, s.country, s.language, s.device
            FROM refresh_runs AS rr
            JOIN sources AS s ON s.source_key = rr.source_key
            WHERE s.app_id = ?
            ORDER BY rr.id DESC
            LIMIT ?
            """,
            (app_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]
