import unittest
from unittest.mock import Mock

from review_intel.google_business import (
    GoogleBusinessScraperClient,
    GoogleBusinessScraperError,
    normalize_business_reviews,
    validate_google_maps_url,
)


class GoogleBusinessTests(unittest.TestCase):
    def test_accepts_google_maps_urls_and_rejects_other_hosts(self) -> None:
        self.assertEqual(
            validate_google_maps_url("https://maps.app.goo.gl/example"),
            "https://maps.app.goo.gl/example",
        )
        with self.assertRaises(GoogleBusinessScraperError):
            validate_google_maps_url("https://example.com/maps")

    def test_normalizes_language_map_and_skips_deleted_or_empty_reviews(self) -> None:
        rows = normalize_business_reviews([
            {"review_id": "a", "rating": "4.0", "review_text": {"en": "Helpful service"}},
            {"review_id": "b", "rating": 1, "review_text": "", "is_deleted": 0},
            {"review_id": "c", "rating": 1, "review_text": "old review", "is_deleted": 1},
        ])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["review_text"], "Helpful service")
        self.assertEqual(rows[0]["rating"], 4)

    def test_client_starts_job_polls_and_reads_reviews(self) -> None:
        session = Mock()
        responses = [
            {"job_id": "job-1", "status": "started"},
            {"job_id": "job-1", "status": "completed", "place_id": "place-1", "reviews_count": 2},
            {"place_id": "place-1", "total": 2, "reviews": [
                {"review_id": "r1", "rating": 5, "review_text": "Great care", "review_date": "2026-10-01"},
                {"review_id": "r2", "rating": 1, "review_text": {"en": "Very poor service"}},
            ]},
        ]

        def make_response(*args, **kwargs):
            response = Mock()
            response.raise_for_status.return_value = None
            response.json.return_value = responses.pop(0)
            return response

        session.request.side_effect = make_response
        client = GoogleBusinessScraperClient(
            "https://scraper.example", "secret", session=session, poll_interval=0
        )
        reviews, metadata = client.fetch_reviews(
            "https://www.google.com/maps/place/Example", 10
        )
        self.assertEqual([row["review_id"] for row in reviews], ["r1", "r2"])
        self.assertEqual(metadata["place_id"], "place-1")
        self.assertEqual(session.request.call_args_list[0].kwargs["headers"]["X-API-Key"], "secret")
        self.assertFalse(session.request.call_args_list[0].kwargs["json"]["download_images"])
        self.assertFalse(session.request.call_args_list[0].kwargs["json"]["export_csv_after_scrape"])


if __name__ == "__main__":
    unittest.main()
