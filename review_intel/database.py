from __future__ import annotations

import sqlite3
import os
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE = PROJECT_ROOT / "data" / "review_intelligence.sqlite3"


try:
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env")
except ImportError:
    if (PROJECT_ROOT / ".env").exists():
        raise RuntimeError(
            "The project has a .env file but python-dotenv is missing. "
            "Install the project requirements before starting the app."
        )


class DatabaseConfigurationError(RuntimeError):
    """A missing or invalid database configuration."""


class _PostgresConnection:
    """Small adapter that keeps the existing SQL helpers backend-neutral."""

    def __init__(self, connection: Any) -> None:
        self._connection = connection
        self._total_changes = 0

    @property
    def total_changes(self) -> int:
        return self._total_changes

    def execute(self, statement: str, parameters: tuple[Any, ...] = ()) -> Any:
        cursor = self._connection.execute(statement.replace("?", "%s"), parameters)
        self._total_changes += max(cursor.rowcount, 0)
        return cursor

    def executemany(self, statement: str, parameters: list[tuple[Any, ...]]) -> Any:
        cursor = self._connection.cursor()
        cursor.executemany(statement.replace("?", "%s"), parameters)
        self._total_changes += max(cursor.rowcount, 0)
        return cursor


def _configured_backend() -> str:
    requested = os.getenv("REVIEW_DB_BACKEND", "").strip().lower()
    if requested:
        if requested not in {"sqlite", "supabase"}:
            raise DatabaseConfigurationError(
                "REVIEW_DB_BACKEND must be either 'sqlite' or 'supabase'."
            )
        return requested
    return "supabase" if os.getenv("SUPABASE_DB_URL", "").strip() else "sqlite"


def _uses_supabase(
    database_path: Path | str = DEFAULT_DATABASE,
    *,
    force_sqlite: bool = False,
) -> bool:
    if force_sqlite or Path(database_path).resolve() != DEFAULT_DATABASE.resolve():
        return False
    backend = _configured_backend()
    if backend == "supabase" and not os.getenv("SUPABASE_DB_URL", "").strip():
        raise DatabaseConfigurationError(
            "Supabase is selected, but SUPABASE_DB_URL is missing. Copy .env.example to .env "
            "and add the database connection string from your Supabase project's Connect panel."
        )
    return backend == "supabase"


def get_backend_name() -> str:
    if _configured_backend() == "supabase":
        return "Supabase Postgres"
    return "Local SQLite"


def _supabase_connection_string() -> str:
    connection_string = os.getenv("SUPABASE_DB_URL", "").strip()
    if not connection_string:
        raise DatabaseConfigurationError("SUPABASE_DB_URL is not set.")
    if "sslmode=" not in connection_string.lower():
        separator = "&" if "?" in connection_string else "?"
        connection_string = f"{connection_string}{separator}sslmode=require"
    return connection_string


@lru_cache(maxsize=2)
def _postgres_pool(connection_string: str) -> Any:
    try:
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool
    except ImportError as exc:
        raise DatabaseConfigurationError(
            "Supabase support needs psycopg. Install the project requirements, then restart the app."
        ) from exc

    pool = ConnectionPool(
        conninfo=connection_string,
        min_size=1,
        max_size=3,
        timeout=15,
        kwargs={"row_factory": dict_row, "connect_timeout": 10},
        open=False,
    )
    try:
        pool.open(wait=True, timeout=15)
    except Exception as exc:
        pool.close()
        raise DatabaseConfigurationError(
            "Could not connect to Supabase. Check the connection string in .env and confirm "
            f"the project is active. Details: {exc}"
        ) from exc
    return pool


@contextmanager
def _connect(
    database_path: Path | str = DEFAULT_DATABASE,
    *,
    force_sqlite: bool = False,
) -> Iterator[Any]:
    if _uses_supabase(database_path, force_sqlite=force_sqlite):
        pool = _postgres_pool(_supabase_connection_string())
        with pool.connection(timeout=15) as connection:
            yield _PostgresConnection(connection)
        return

    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def initialize_database(
    database_path: Path | str = DEFAULT_DATABASE,
    *,
    force_sqlite: bool = False,
) -> None:
    use_supabase = _uses_supabase(database_path, force_sqlite=force_sqlite)
    with _connect(database_path, force_sqlite=force_sqlite) as connection:
        if use_supabase:
            postgres_schema = (
                """CREATE TABLE IF NOT EXISTS sources (
                    source_key TEXT PRIMARY KEY,
                    app_id TEXT NOT NULL,
                    app_url TEXT NOT NULL,
                    country TEXT NOT NULL,
                    language TEXT NOT NULL,
                    device TEXT NOT NULL DEFAULT 'android',
                    tracking_started_at TEXT NOT NULL,
                    last_synced_at TEXT,
                    created_at TEXT NOT NULL
                )""",
                """CREATE TABLE IF NOT EXISTS reviews (
                    source_key TEXT NOT NULL REFERENCES sources(source_key) ON DELETE CASCADE,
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
                    PRIMARY KEY (source_key, review_id)
                )""",
                """CREATE TABLE IF NOT EXISTS refresh_runs (
                    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                    source_key TEXT NOT NULL REFERENCES sources(source_key) ON DELETE CASCADE,
                    started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL,
                    review_count INTEGER NOT NULL,
                    credits_used REAL,
                    status TEXT NOT NULL,
                    detail TEXT
                )""",
                """CREATE INDEX IF NOT EXISTS idx_reviews_date ON reviews(review_date)""",
                """CREATE INDEX IF NOT EXISTS idx_sources_app ON sources(app_id)""",
            )
            for statement in postgres_schema:
                connection.execute(statement)
        else:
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
            rating_column = next(
                (column for column in review_columns if column["name"] == "rating"), None
            )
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
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS play_store_metrics (
                app_id TEXT PRIMARY KEY,
                checked_at TEXT NOT NULL,
                average_rating REAL,
                rating_count INTEGER,
                installs_display TEXT,
                histogram_json TEXT NOT NULL
            )
            """
        )
        # Preserve which storefront/language feeds returned each review when
        # older per-feed copies are collapsed into one app-level review row.
        connection.execute(
            """
            INSERT INTO review_feed_memberships (
                source_key, review_id, first_seen_at
            )
            SELECT source_key, review_id, collected_at FROM reviews WHERE 1 = 1
            ON CONFLICT DO NOTHING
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
        duplicates_by_identity: dict[tuple[str, str], list[Any]] = {}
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
    if _uses_supabase(database_path):
        feed_aggregation = """
                   (
                       SELECT STRING_AGG(DISTINCT feed_source.country || '|' || feed_source.language, ',')
                       FROM review_feed_memberships AS membership
                       JOIN sources AS feed_source
                           ON feed_source.source_key = membership.source_key
                       WHERE membership.review_id = r.review_id
                         AND feed_source.app_id = s.app_id
                         AND feed_source.device = s.device
                   ) AS source_feeds
        """
    else:
        feed_aggregation = """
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
        """
    with _connect(database_path) as connection:
        rows = connection.execute(
            f"""
            SELECT r.*, s.app_id, s.country, s.language AS source_language,
                   s.device, s.app_url,
                   {feed_aggregation}
            FROM reviews AS r
            JOIN sources AS s ON s.source_key = r.source_key
            WHERE s.app_id = ?
            ORDER BY r.review_date DESC, r.collected_at DESC
            """,
            (app_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def save_play_store_metrics(
    app_id: str,
    metrics: dict[str, Any],
    database_path: Path | str = DEFAULT_DATABASE,
) -> None:
    with _connect(database_path) as connection:
        connection.execute(
            """
            INSERT INTO play_store_metrics (
                app_id, checked_at, average_rating, rating_count,
                installs_display, histogram_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(app_id) DO UPDATE SET
                checked_at = excluded.checked_at,
                average_rating = excluded.average_rating,
                rating_count = excluded.rating_count,
                installs_display = excluded.installs_display,
                histogram_json = excluded.histogram_json
            """,
            (
                app_id,
                utc_now(),
                metrics.get("average_rating"),
                metrics.get("rating_count"),
                metrics.get("installs_display"),
                json.dumps(metrics.get("histogram") or [0, 0, 0, 0, 0]),
            ),
        )


def get_play_store_metrics(
    app_id: str,
    database_path: Path | str = DEFAULT_DATABASE,
) -> dict[str, Any] | None:
    with _connect(database_path) as connection:
        row = connection.execute(
            "SELECT * FROM play_store_metrics WHERE app_id = ?",
            (app_id,),
        ).fetchone()
    if not row:
        return None
    result = dict(row)
    try:
        result["histogram"] = json.loads(result.pop("histogram_json"))
    except (TypeError, json.JSONDecodeError):
        result["histogram"] = [0, 0, 0, 0, 0]
    return result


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
                INSERT INTO review_feed_memberships (
                    source_key, review_id, first_seen_at
                ) VALUES (?, ?, ?)
                ON CONFLICT DO NOTHING
                """,
                (key, review_id, collected_at),
            )
    return changed_reviews


def copy_sqlite_to_supabase(
    database_path: Path | str = DEFAULT_DATABASE,
) -> dict[str, int]:
    """Copy local review data to Supabase once, retaining the original SQLite file."""
    if _configured_backend() != "supabase":
        raise DatabaseConfigurationError(
            "Select Supabase with REVIEW_DB_BACKEND=supabase and set SUPABASE_DB_URL before migrating."
        )

    initialize_database(database_path, force_sqlite=True)
    initialize_database()

    table_columns = {
        "sources": (
            "source_key, app_id, app_url, country, language, device, "
            "tracking_started_at, last_synced_at, created_at"
        ),
        "play_store_metrics": (
            "app_id, checked_at, average_rating, rating_count, installs_display, histogram_json"
        ),
        "reviews": (
            "source_key, review_id, rating, review_text, review_title, review_date, "
            "language, app_version, sentiment, sentiment_score, sentiment_model, collected_at"
        ),
        "review_feed_memberships": "source_key, review_id, first_seen_at",
        "refresh_runs": (
            "id, source_key, started_at, finished_at, review_count, credits_used, status, detail"
        ),
    }
    copied: dict[str, int] = {}
    with _connect(database_path, force_sqlite=True) as local, _connect() as remote:
        for table, columns in table_columns.items():
            column_names = [column.strip() for column in columns.split(",")]
            local_rows = local.execute(f"SELECT {columns} FROM {table}").fetchall()
            placeholders = ", ".join("?" for _ in column_names)
            before_copy = remote.total_changes
            if local_rows:
                remote.executemany(
                    f"INSERT INTO {table} ({columns}) VALUES ({placeholders}) ON CONFLICT DO NOTHING",
                    [tuple(row[column] for column in column_names) for row in local_rows],
                )
            copied[table] = remote.total_changes - before_copy

        remote.execute(
            """
            SELECT setval(
                pg_get_serial_sequence('refresh_runs', 'id'),
                COALESCE(MAX(id), 1),
                MAX(id) IS NOT NULL
            ) FROM refresh_runs
            """
        )
    return copied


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
