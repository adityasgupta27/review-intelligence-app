"""Copy the existing local SQLite review data to the configured Supabase database."""

from __future__ import annotations

from review_intel.database import (
    DatabaseConfigurationError,
    copy_sqlite_to_supabase,
)


def main() -> None:
    try:
        counts = copy_sqlite_to_supabase()
    except DatabaseConfigurationError as exc:
        raise SystemExit(str(exc)) from exc
    except Exception as exc:
        raise SystemExit(f"The copy did not finish. Check your .env settings and try again. Details: {exc}") from exc

    print("Local review data was copied to Supabase. Your original SQLite database is still available.")
    for table, count in counts.items():
        print(f"{table}: {count} rows copied")


if __name__ == "__main__":
    main()
