import unittest

from review_intel.keywords import (
    LANGUAGE_LABELS,
    NEGATIVE_KEYWORDS,
    POSITIVE_KEYWORDS,
    count_curated_keywords,
    detect_review_language,
    search_reviews_by_keyword,
)


class CuratedKeywordTests(unittest.TestCase):
    def test_supplied_keyword_lists_are_loaded(self) -> None:
        self.assertIn("highly recommended", POSITIVE_KEYWORDS)
        self.assertIn("refund pending", NEGATIVE_KEYWORDS)
        self.assertGreater(len(POSITIVE_KEYWORDS), 100)
        self.assertGreater(len(NEGATIVE_KEYWORDS), 200)
        self.assertEqual(LANGUAGE_LABELS, ("English", "Hindi", "Hinglish"))

    def test_counts_each_keyword_once_per_unique_review_and_groups_languages(self) -> None:
        reviews = [
            {
                "review_id": "english-in",
                "country": "in",
                "source_language": "en",
                "review_text": "Great, GREAT service. Highly recommended!",
            },
            {
                "review_id": "english-in",
                "country": "us",
                "source_language": "en",
                "review_text": "Great, GREAT service. Highly recommended!",
            },
            {
                "review_id": "english-us",
                "country": "us",
                "source_language": "en",
                "review_text": "The service was terrible; a waste of money.",
            },
            {
                "review_id": "hindi-latin",
                "review_text": "Bahut badhiya, dil se recommend.",
            },
            {"review_id": "hindi-script", "review_text": "बहुत अच्छा अनुभव"},
        ]

        counts = {
            (row["category"], row["keyword"]): row
            for row in count_curated_keywords(reviews)
        }

        self.assertEqual(counts[("positive", "great")]["reviews"], 1)
        self.assertEqual(counts[("positive", "great")]["English"], 1)
        self.assertEqual(counts[("positive", "highly recommended")]["reviews"], 1)
        self.assertEqual(counts[("negative", "terrible")]["English"], 1)
        self.assertEqual(counts[("negative", "waste of money")]["reviews"], 1)
        self.assertEqual(counts[("positive", "bahut badhiya")]["Hinglish"], 1)
        self.assertEqual(counts[("positive", "good")]["Hindi"], 0)

    def test_language_detection_combines_regional_english_and_labels_hindi_mix(self) -> None:
        self.assertEqual(
            detect_review_language({"country": "us", "source_language": "en", "review_text": "Great service"}),
            "English",
        )
        self.assertEqual(
            detect_review_language({"country": "gb", "source_language": "en", "review_text": "Good service"}),
            "English",
        )
        self.assertEqual(detect_review_language({"review_text": "बहुत अच्छा"}), "Hindi")
        self.assertEqual(detect_review_language({"review_text": "bahut achha service"}), "Hinglish")
        self.assertEqual(detect_review_language({"review_text": "बहुत good"}), "Hinglish")

    def test_search_returns_every_matching_review_and_normalizes_punctuation(self) -> None:
        reviews = [
            {"review_id": "1", "review_text": "The nanny didn’t show up!"},
            {"review_id": "2", "review_text": "They did not show up."},
            {"review_id": "3", "review_text": "This is the worst app."},
            {"review_id": "4", "review_text": "Badminton lessons were fun."},
        ]

        self.assertEqual(
            [row["review_id"] for row in search_reviews_by_keyword(reviews, "didn't show up")],
            ["1"],
        )
        self.assertEqual(
            [row["review_id"] for row in search_reviews_by_keyword(reviews, "bad")],
            [],
        )
        self.assertEqual(search_reviews_by_keyword(reviews, "  "), [])


if __name__ == "__main__":
    unittest.main()
