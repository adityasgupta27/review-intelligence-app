import unittest

from review_intel.comparison import (
    build_google_business_company_summary,
    build_company_summary,
    build_keyword_comparison_rows,
    parse_comparison_entries,
    parse_google_business_comparison_entries,
)


class ComparisonTests(unittest.TestCase):
    def test_parses_labeled_urls_and_rejects_duplicate_apps(self) -> None:
        entries, errors = parse_comparison_entries(
            "Broomees | https://play.google.com/store/apps/details?id=app.one\n"
            "Second | https://play.google.com/store/apps/details?id=app.two&ref=share"
        )

        self.assertEqual(errors, [])
        self.assertEqual([entry["label"] for entry in entries], ["Broomees", "Second"])
        self.assertEqual([entry["app_id"] for entry in entries], ["app.one", "app.two"])

        duplicate_entries, duplicate_errors = parse_comparison_entries(
            "https://play.google.com/store/apps/details?id=app.one\n"
            "https://play.google.com/store/apps/details?id=app.one&ref=share"
        )
        self.assertEqual(len(duplicate_entries), 1)
        self.assertIn("listed more than once", duplicate_errors[0])

    def test_requires_two_valid_google_play_listing_urls(self) -> None:
        entries, errors = parse_comparison_entries(
            "https://www.example.com/business\nhttps://play.google.com/store/search?q=app"
        )

        self.assertEqual(entries, [])
        self.assertEqual(len(errors), 2)

        one_entry, one_error = parse_comparison_entries(
            "https://play.google.com/store/apps/details?id=app.one"
        )
        self.assertEqual(len(one_entry), 1)
        self.assertIn("at least two", one_error[0])

    def test_parses_labeled_google_business_urls_and_rejects_duplicates(self) -> None:
        entries, errors = parse_google_business_comparison_entries(
            "GoNanny | https://www.google.com/maps/place/GoNanny?entry=ttu&cid=123\n"
            "Other | https://maps.app.goo.gl/example"
        )
        self.assertEqual(errors, [])
        self.assertEqual([entry["label"] for entry in entries], ["GoNanny", "Other"])
        self.assertTrue(entries[0]["app_id"].startswith("gbp-"))

        duplicates, duplicate_errors = parse_google_business_comparison_entries(
            "https://www.google.com/maps/place/GoNanny?entry=ttu\n"
            "https://www.google.com/maps/place/GoNanny?g_ep=123"
        )
        self.assertEqual(len(duplicates), 1)
        self.assertIn("included more than once", duplicate_errors[0])

    def test_google_business_summary_uses_only_rated_written_reviews(self) -> None:
        summary = build_google_business_company_summary(
            label="Profile A",
            app_id="gbp-a",
            app_url="https://www.google.com/maps/place/A",
            reviews=[
                {"review_id": "1", "review_text": "Great", "rating": 5, "sentiment": "positive"},
                {"review_id": "2", "review_text": "Poor", "rating": 1, "sentiment": "negative"},
                {"review_id": "3", "review_text": "No stars", "rating": None, "sentiment": "neutral"},
            ],
        )
        self.assertEqual(summary["written_reviews"], 3)
        self.assertEqual(summary["rating_count"], 2)
        self.assertEqual(summary["average_rating"], 3)
        self.assertEqual(summary["histogram"], [1, 0, 0, 0, 1])
        self.assertIsNone(summary["installs_display"])

    def test_summarizes_sentiment_and_listing_wide_rating_metrics(self) -> None:
        summary = build_company_summary(
            label="Company A",
            app_id="app.one",
            app_url="https://play.google.com/store/apps/details?id=app.one",
            reviews=[
                {"review_id": "1", "review_text": "Great service", "sentiment": "positive"},
                {"review_id": "1", "review_text": "Great service", "sentiment": "positive"},
                {"review_id": "2", "review_text": "Refund pending", "sentiment": "negative"},
                {"review_id": "3", "review_text": "Average", "sentiment": "neutral"},
            ],
            store_metrics={
                "average_rating": 4.2,
                "rating_count": 11,
                "installs_display": "1,000+",
                "histogram": [2, 1, 0, 3, 5],
            },
        )

        self.assertEqual(summary["written_reviews"], 3)
        self.assertEqual(summary["positive_reviews"], 1)
        self.assertEqual(summary["neutral_reviews"], 1)
        self.assertEqual(summary["negative_reviews"], 1)
        self.assertEqual(summary["rating_count"], 11)
        self.assertEqual(summary["histogram"], [2, 1, 0, 3, 5])

    def test_keyword_comparison_reports_distinct_matches_per_url(self) -> None:
        rows = build_keyword_comparison_rows(
            [
                {
                    "label": "Company A",
                    "app_id": "app.one",
                    "app_url": "https://play.google.com/store/apps/details?id=app.one",
                    "reviews": [
                        {"review_id": "1", "review_text": "Great service"},
                        {"review_id": "1", "review_text": "Great service"},
                    ],
                },
                {
                    "label": "Company B",
                    "app_id": "app.two",
                    "app_url": "https://play.google.com/store/apps/details?id=app.two",
                    "reviews": [
                        {"review_id": "2", "review_text": "Great service"},
                        {"review_id": "3", "review_text": "Refund pending"},
                    ],
                },
            ]
        )
        matching = {
            (row["category"], row["keyword"], row["company"]): row
            for row in rows
        }

        self.assertEqual(matching[("positive", "great", "Company A")]["reviews"], 1)
        self.assertEqual(matching[("positive", "great", "Company B")]["reviews"], 1)
        self.assertEqual(matching[("negative", "refund pending", "Company B")]["reviews"], 1)
        self.assertEqual(
            matching[("positive", "great", "Company A")]["url"],
            "https://play.google.com/store/apps/details?id=app.one",
        )


if __name__ == "__main__":
    unittest.main()
