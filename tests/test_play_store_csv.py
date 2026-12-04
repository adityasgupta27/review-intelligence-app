import unittest

from review_intel.play_store import normalize_reviews


class PlayStoreCsvTests(unittest.TestCase):
    def test_accepts_google_reviews_scraper_pro_text_en_column(self) -> None:
        rows = [
            {
                "review_id": "review-1",
                "rating": "5.0",
                "review_date": "2026-10-03T06:30:48+00:00",
                "language": "en",
                "text_en": "Wonderful care and excellent support.",
            },
            {
                "review_id": "review-2",
                "rating": "1.0",
                "review_date": "2026-10-04T06:30:48+00:00",
                "text_en": "   ",
            },
        ]

        normalized = normalize_reviews(
            rows,
            fallback_language="auto",
            allow_no_rating=True,
        )

        self.assertEqual(len(normalized), 1)
        self.assertEqual(normalized[0]["review_id"], "review-1")
        self.assertEqual(normalized[0]["rating"], 5)
        self.assertEqual(normalized[0]["review_text"], "Wonderful care and excellent support.")
        self.assertEqual(normalized[0]["review_date"], "2026-10-03T06:30:48+00:00")
        self.assertEqual(normalized[0]["language"], "en")

    def test_prefers_nonempty_text_en_when_review_text_is_blank(self) -> None:
        normalized = normalize_reviews(
            [{"review_text": "", "text_en": "Translated review", "rating": "4"}],
            fallback_language="auto",
            allow_no_rating=True,
        )

        self.assertEqual(len(normalized), 1)
        self.assertEqual(normalized[0]["review_text"], "Translated review")


if __name__ == "__main__":
    unittest.main()
