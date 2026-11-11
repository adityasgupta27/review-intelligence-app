from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Iterable, Mapping


# Starter phrase library based on the caregiving review examples supplied by
# the user. Keep these phrase lists deliberately readable and easy to extend.
THEME_LIBRARY: tuple[dict[str, Any], ...] = (
    {
        "theme": "Safety & trust",
        "severity": "Critical",
        "default_target": "Caregiver / safety",
        "negative": (
            "unsafe",
            "safety issue",
            "security concern",
            "child endangerment",
            "risk to child",
            "dangerous",
            "abusive",
            "abuse",
            "mistreatment",
            "rough handling",
            "left child unattended",
            "unattended baby",
            "sleeping on duty",
            "theft",
            "stealing",
            "fake identity",
            "identity mismatch",
            "not trustworthy",
            "would not trust",
            "wouldn't trust",
            "background check not done",
            "police verification not done",
        ),
        "positive": (
            "felt safe",
            "trusted nanny",
            "trustworthy",
            "verified nanny",
            "police verified",
            "background verified",
            "safe with the baby",
            "good with my child",
        ),
        "topics": ("safety", "security", "trust", "background check", "police verification"),
    },
    {
        "theme": "Fraud & honesty",
        "severity": "Critical",
        "default_target": "Agency / company",
        "negative": (
            "scam", "fraud", "fraudulent", "fake company", "fraud company", "cheating",
            "cheaters", "deceiving", "deception", "dishonest", "unethical", "shady",
            "suspicious", "malpractice", "conman", "ripoff", "robbed", "looted", "loot",
            "loot liya", "paise kha gaye",
            "paise lekar bhaag gaye", "dhokha diya", "money trap", "money minded",
        ),
        "positive": (
            "honest company", "transparent pricing", "trustworthy company", "legitimate company",
            "no hidden charges",
        ),
        "topics": ("fraud", "scam", "honesty"),
    },
    {
        "theme": "Caregiver quality",
        "severity": "Medium",
        "default_target": "Caregiver",
        "negative": (
            "inexperienced",
            "untrained",
            "unqualified",
            "incompetent",
            "incapable",
            "careless",
            "negligent",
            "irresponsible",
            "unprofessional",
            "unskilled",
            "poorly trained",
            "not suitable",
            "unsuitable",
            "unfit",
            "unhygienic",
            "poor hygiene",
            "careless handling",
            "no childcare skills",
            "not baby friendly",
            "unable to handle baby",
            "cannot handle infant",
            "bad attitude",
            "rude",
            "arrogant",
            "disrespectful",
            "lazy",
            "inattentive",
        ),
        "positive": (
            "experienced nanny",
            "experienced caregiver",
            "well trained",
            "trained nanny",
            "professional caregiver",
            "caring nanny",
            "caring caregiver",
            "gentle with the baby",
            "patient with the baby",
            "good with infants",
            "baby friendly",
            "polite and professional",
            "kind and caring",
        ),
        "topics": ("nanny", "caregiver", "babysitter", "maid", "childcare"),
    },
    {
        "theme": "Reliability & attendance",
        "severity": "High",
        "default_target": "Caregiver",
        "negative": (
            "disappeared",
            "vanished",
            "ran away",
            "absconded",
            "left suddenly",
            "left abruptly",
            "abandoned the child",
            "stopped coming",
            "stopped showing up",
            "never arrived",
            "never came",
            "no show",
            "did not turn up",
            "didn't turn up",
            "failed to arrive",
            "went missing",
            "left without notice",
            "quit suddenly",
            "left midway",
            "unreliable attendance",
        ),
        "positive": (
            "always on time",
            "reliable attendance",
            "never missed a day",
            "arrived on time",
            "showed up on time",
            "dependable caregiver",
            "very reliable",
        ),
        "topics": ("attendance", "punctual", "late", "no show"),
    },
    {
        "theme": "Payment & refunds",
        "severity": "High",
        "default_target": "Agency / company",
        "negative": (
            "refund denied",
            "refund refused",
            "refund delayed",
            "delayed refund",
            "partial refund",
            "refund not received",
            "no refund",
            "refund pending",
            "money not returned",
            "charged twice",
            "overcharged",
            "hidden charges",
            "extra charges",
            "payment stuck",
            "payment deducted",
            "cheated financially",
            "payment fraud",
            "kept my money",
            "money wasted",
            "paisa barbaad",
            "refund nahi diya",
        ),
        "positive": (
            "refund received",
            "got my refund",
            "refund was provided",
            "money was refunded",
            "money returned",
            "refund processed",
            "refunded within",
            "got my money back",
        ),
        "topics": ("refund", "payment", "advance payment", "booking amount", "cancellation fee"),
    },
    {
        "theme": "Placement & service delivery",
        "severity": "High",
        "default_target": "Agency / company",
        "negative": (
            "poor service",
            "worst service",
            "pathetic service",
            "no service",
            "service not provided",
            "service not delivered",
            "placement failure",
            "no placement",
            "no candidate",
            "no nanny",
            "unsuitable candidate",
            "placement delayed",
            "incomplete service",
            "failed commitment",
            "service nahi mili",
            "bekaar service",
            "bakwas service",
            "bilkul useless",
            "kaam ki nahi hai",
            "mat lena service",
            "avoid this company",
            "stay away",
            "never again",
            "worst experience ever",
        ),
        "positive": (
            "service delivered as promised",
            "successful placement",
            "suitable candidate",
            "found a nanny quickly",
            "placement was quick",
            "good service",
            "excellent service",
        ),
        "topics": ("placement", "service delivery", "candidate", "nanny placement"),
    },
    {
        "theme": "Customer support & communication",
        "severity": "Medium",
        "default_target": "Support team",
        "negative": (
            "no response",
            "no reply",
            "ignored my calls",
            "calls ignored",
            "messages ignored",
            "not answering calls",
            "not picking calls",
            "unresponsive",
            "unreachable",
            "poor support",
            "no resolution",
            "unresolved complaint",
            "no follow up",
            "rude staff",
            "manager not responding",
            "blocked my number",
            "no accountability",
            "koi response nahi",
            "phone nahi uthate",
        ),
        "positive": (
            "quick response",
            "responded quickly",
            "resolved my issue",
            "helpful support",
            "support was helpful",
            "answered promptly",
            "good customer support",
            "responsive team",
            "kept me updated",
        ),
        "topics": ("customer support", "customer care", "communication", "follow up", "response"),
    },
    {
        "theme": "Replacement & continuity",
        "severity": "High",
        "default_target": "Agency / company",
        "negative": (
            "replacement unavailable",
            "replacement refused",
            "replacement denied",
            "replacement delayed",
            "no replacement",
            "no backup",
            "replacement not provided",
            "unsuitable replacement",
            "changed without notice",
            "frequent changes",
            "multiple nannies",
            "high turnover",
            "inconsistent caregiver",
            "no continuity",
            "caregiver left",
            "nanny quit",
            "nanny bhaag gayi",
            "maid bhaag gayi",
        ),
        "positive": (
            "replacement provided",
            "sent a replacement",
            "quick replacement",
            "immediate replacement",
            "suitable replacement",
            "backup was provided",
            "consistent caregiver",
            "same caregiver throughout",
        ),
        "topics": ("replacement", "backup caregiver", "caregiver changed", "continuity"),
    },
    {
        "theme": "Promises & transparency",
        "severity": "High",
        "default_target": "Agency / company",
        "negative": (
            "false promises",
            "empty promises",
            "promised but not delivered",
            "commitment not fulfilled",
            "false advertisement",
            "misleading advertisement",
            "misleading information",
            "hidden conditions",
            "fake promises",
            "bait and switch",
            "terms not disclosed",
            "wrong information",
        ),
        "positive": (
            "delivered as promised",
            "promise kept",
            "commitment fulfilled",
            "transparent communication",
            "terms were clear",
            "accurate information",
        ),
        "topics": ("promised", "guaranteed replacement", "advertised", "commitment"),
    },
    {
        "theme": "Pricing & value",
        "severity": "Low",
        "default_target": "Agency / company",
        "negative": (
            "overpriced",
            "not worth it",
            "unreasonable price",
            "exorbitant",
            "poor value",
            "money wasted",
            "high commission",
            "high platform fee",
            "unnecessary charges",
            "extra money demanded",
            "price mismatch",
            "charges not disclosed",
        ),
        "positive": (
            "value for money",
            "worth the price",
            "reasonable price",
            "affordable service",
            "fair pricing",
        ),
        "topics": ("pricing", "price", "cost", "subscription fee", "platform fee"),
    },
    {
        "theme": "App & technical issues",
        "severity": "Medium",
        "default_target": "App / technical",
        "negative": (
            "app not working",
            "app crash",
            "app keeps crashing",
            "login problem",
            "unable to login",
            "otp issue",
            "blank screen",
            "app stuck",
            "booking failed",
            "payment failed",
            "technical issue",
            "profile not loading",
            "unable to contact",
            "data missing",
            "app useless",
        ),
        "positive": (
            "app works well",
            "easy to use",
            "easy to book",
            "smooth booking",
            "booking was easy",
            "simple to use",
        ),
        "topics": ("login", "otp", "booking", "technical issue", "app experience"),
    },
)


NEGATIVE_CUES = (
    "not provided",
    "not delivered",
    "not received",
    "not resolved",
    "no response",
    "no refund",
    "no replacement",
    "never arrived",
    "never came",
    "not worth it",
    "worst",
    "terrible",
    "pathetic",
    "awful",
    "useless",
    "disappointing",
    "dissatisfied",
    "unhappy",
    "failed",
    "failure",
    "refused",
    "denied",
    "ignored",
    "unresponsive",
    "unreachable",
    "delayed",
    "slow",
    "careless",
    "negligent",
    "rude",
    "overpriced",
    "expensive",
    "costly",
    "unreliable",
    "late",
    "wasted",
    "incomplete",
    "bad",
    "poor",
)
POSITIVE_CUES = (
    "value for money",
    "worth the price",
    "very reliable",
    "always on time",
    "excellent",
    "amazing",
    "wonderful",
    "helpful",
    "responsive",
    "reliable",
    "professional",
    "caring",
    "polite",
    "quick",
    "prompt",
    "smooth",
    "affordable",
    "satisfied",
    "happy",
    "resolved",
    "received",
    "provided",
    "delivered",
    "returned",
    "replaced",
    "verified",
    "safe",
    "friendly",
    "kind",
    "experienced",
    "trained",
    "gentle",
    "patient",
    "comfortable",
    "fantastic",
    "great",
    "good",
)

NEGATION_WORDS = (
    "not",
    "no",
    "never",
    "without",
    "hardly",
    "isn't",
    "wasn't",
    "weren't",
    "didn't",
    "don't",
    "doesn't",
    "can't",
    "cannot",
    "couldn't",
    "wouldn't",
    "nahi",
    "nahin",
    "mat",
)
ONGOING_CUES = (
    "unresolved",
    "not resolved",
    "not provided",
    "not delivered",
    "still waiting",
    "still no",
    "pending",
    "yet to",
    "never received",
    "not received",
    "no resolution",
    "refund denied",
    "refund refused",
    "replacement denied",
    "replacement refused",
)
RESOLVED_CUES = (
    "resolved",
    "fixed",
    "received",
    "returned",
    "refunded",
    "replaced",
    "provided",
    "delivered",
    "sorted out",
    "taken care of",
    "got my money back",
)
CONTRAST_WORDS = re.compile(r"\b(?:but|however|although|though|whereas|yet)\b", re.IGNORECASE)


def _phrase_tokens(phrase: str) -> list[str]:
    normalized = phrase.casefold().replace("’", "'").replace("‘", "'")
    return re.findall(r"[\w]+(?:'[\w]+)*", normalized, flags=re.UNICODE)


@lru_cache(maxsize=2048)
def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    tokens = _phrase_tokens(phrase)
    if not tokens:
        return re.compile(r"(?!)")
    body = r"[\W_]+".join(re.escape(token) for token in tokens)
    return re.compile(rf"(?<!\w){body}(?!\w)", re.IGNORECASE | re.UNICODE)


def _find_spans(text: str, phrases: Iterable[str]) -> list[tuple[str, int, int]]:
    matches: list[tuple[str, int, int]] = []
    seen: set[tuple[str, int, int]] = set()
    search_text = text.replace("’", "'").replace("‘", "'")
    for phrase in phrases:
        if not phrase:
            continue
        for match in _phrase_pattern(phrase).finditer(search_text):
            item = (phrase, match.start(), match.end())
            if item not in seen:
                seen.add(item)
                matches.append(item)
    return sorted(matches, key=lambda item: (item[1], item[2], item[0].casefold()))


def _clause_for_span(text: str, start: int, end: int) -> tuple[str, int]:
    """Return the contrast-delimited clause containing a phrase and its offset."""
    sentence_start = max((text.rfind(mark, 0, start) for mark in ".!?;\n"), default=-1) + 1
    right_candidates = [position for mark in ".!?;\n" if (position := text.find(mark, end)) >= 0]
    sentence_end = min(right_candidates) if right_candidates else len(text)
    segment = text[sentence_start:sentence_end]
    relative_start = start - sentence_start
    relative_end = end - sentence_start
    clause_start = 0
    clause_end = len(segment)
    for contrast in CONTRAST_WORDS.finditer(segment):
        if contrast.end() <= relative_start:
            clause_start = contrast.end()
        elif contrast.start() >= relative_end:
            clause_end = contrast.start()
            break
    raw_clause = segment[clause_start:clause_end]
    trimmed_clause = raw_clause.strip(" ,:-")
    leading_trim = len(raw_clause) - len(raw_clause.lstrip(" ,:-"))
    return trimmed_clause, sentence_start + clause_start + leading_trim


def _is_negated(text: str, start: int) -> bool:
    prefix = text[max(0, start - 42):start].casefold().replace("’", "'").replace("‘", "'")
    for word in NEGATION_WORDS:
        if re.search(rf"\b{re.escape(word)}(?:\s+\w+){{0,2}}\s*$", prefix):
            if word == "no" and re.search(r"\bnot\s+only\b", prefix):
                continue
            return True
    return False


def _context_polarity(context: str) -> str:
    negative_spans = _find_spans(context, NEGATIVE_CUES)
    positive_spans = _find_spans(context, POSITIVE_CUES)
    signals: set[str] = set()
    for phrase, start, _ in negative_spans:
        signals.add("positive" if _is_negated(context, start) else "negative")
    for phrase, start, _ in positive_spans:
        signals.add("negative" if _is_negated(context, start) else "positive")
    if "negative" in signals and "positive" in signals:
        return "mixed"
    if "negative" in signals:
        return "negative"
    if "positive" in signals:
        return "positive"
    return "unclear"


def _polarity_for_match(kind: str, context: str, phrase_start: int, context_start: int) -> str:
    if kind == "topic":
        return _context_polarity(context)
    polarity = kind
    if _is_negated(context, phrase_start - context_start):
        polarity = "positive" if polarity == "negative" else "negative"
    return polarity


def _resolution_status(context: str) -> str:
    ongoing_spans = _find_spans(context, ONGOING_CUES)
    resolved_spans = _find_spans(context, RESOLVED_CUES)
    ongoing = bool(ongoing_spans)
    resolved = any(
        not any(start <= resolved_start and end >= resolved_end for _phrase, start, end in ongoing_spans)
        for _resolved_phrase, resolved_start, resolved_end in resolved_spans
    )
    if ongoing and resolved:
        return "Mixed / unclear"
    if ongoing:
        return "Ongoing / unresolved"
    if resolved:
        return "Resolved / received"
    return "Not stated"


def _target_for_context(context: str, default_target: str) -> str:
    candidates: list[tuple[str, tuple[str, ...]]] = [
        ("Support team", ("support", "customer care", "customer service", "staff", "manager")),
        ("App / technical", ("app", "application", "login", "otp", "screen", "booking", "technical")),
        ("Caregiver", ("nanny", "caregiver", "babysitter", "maid", "worker")),
        ("Agency / company", ("agency", "company", "provider")),
    ]
    found = [
        label
        for label, words in candidates
        if _find_spans(context, words)
    ]
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        return "Multiple / unclear"
    return default_target


def _aggregate_polarity(values: Iterable[str]) -> str:
    labels = set(values)
    has_positive = "positive" in labels
    has_negative = "negative" in labels
    if "mixed" in labels or (has_positive and has_negative):
        return "mixed"
    if has_negative:
        return "negative"
    if has_positive:
        return "positive"
    return "unclear"


def _excerpt(context: str, phrase: str, full_text: str, start: int, end: int) -> str:
    if context:
        return context.strip()[:320]
    left = max(0, start - 90)
    right = min(len(full_text), end + 130)
    excerpt = full_text[left:right].strip()
    if left:
        excerpt = "…" + excerpt
    if right < len(full_text):
        excerpt += "…"
    return excerpt[:320]


def analyze_review_themes(reviews: Iterable[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract caregiving themes, unique-review counts, phrase counts, and evidence rows.

    This is a transparent dictionary-and-context heuristic. It does not verify
    the truth of a review or infer a reviewer's intent.
    """
    details: list[dict[str, Any]] = []
    phrase_review_polarities: dict[tuple[str, str, str], dict[str, Any]] = {}
    phrase_display: dict[tuple[str, str], str] = {}
    sample_review_keys: set[str] = set()

    for index, review in enumerate(reviews):
        review_text = str(review.get("review_text") or "").strip()
        title = str(review.get("review_title") or "").strip()
        full_text = f"{title}. {review_text}" if title else review_text
        if not full_text:
            continue
        review_id = str(review.get("review_id") or f"row-{index}")
        source_key = str(review.get("source_key") or "")
        review_key = f"{source_key}|{review_id}"
        sample_review_keys.add(review_key)

        for theme_rule in THEME_LIBRARY:
            occurrences: list[dict[str, Any]] = []
            phrase_groups = (
                ("negative", theme_rule["negative"]),
                ("positive", theme_rule["positive"]),
                ("topic", theme_rule["topics"]),
            )
            for kind, phrases in phrase_groups:
                for phrase, start, end in _find_spans(full_text, phrases):
                    context, context_start = _clause_for_span(full_text, start, end)
                    polarity = _polarity_for_match(kind, context, start, context_start)
                    status = _resolution_status(context)
                    target = _target_for_context(context, theme_rule["default_target"])
                    occurrences.append(
                        {
                            "phrase": phrase,
                            "polarity": polarity,
                            "resolution": status,
                            "target": target,
                            "excerpt": _excerpt(context, phrase, full_text, start, end),
                        }
                    )
                    phrase_key = (theme_rule["theme"], phrase.casefold(), review_key)
                    phrase_review_polarities.setdefault(phrase_key, {"labels": set(), "display": {}})
                    phrase_review_polarities[phrase_key]["labels"].add(polarity)
                    phrase_review_polarities[phrase_key]["display"]["phrase"] = phrase
                    phrase_display[(theme_rule["theme"], phrase.casefold())] = phrase

            if not occurrences:
                continue
            polarity = _aggregate_polarity(item["polarity"] for item in occurrences)
            targets = {item["target"] for item in occurrences}
            statuses = {item["resolution"] for item in occurrences if item["resolution"] != "Not stated"}
            target = next(iter(targets)) if len(targets) == 1 else "Multiple / unclear"
            resolution = next(iter(statuses)) if len(statuses) == 1 else (
                "Mixed / unclear" if statuses else "Not stated"
            )
            snippets = list(dict.fromkeys(item["excerpt"] for item in occurrences if item["excerpt"]))
            phrases = list(dict.fromkeys(item["phrase"] for item in occurrences))
            details.append(
                {
                    "review_key": review_key,
                    "review_id": review_id,
                    "review_date": review.get("review_date") or "",
                    "rating": review.get("rating"),
                    "theme": theme_rule["theme"],
                    "severity": theme_rule["severity"],
                    "polarity": polarity,
                    "target": target,
                    "resolution": resolution,
                    "phrases": ", ".join(phrases),
                    "excerpt": " | ".join(snippets[:2])[:420],
                }
            )

    category_summary: list[dict[str, Any]] = []
    for theme_rule in THEME_LIBRARY:
        theme_details = [item for item in details if item["theme"] == theme_rule["theme"]]
        if not theme_details:
            continue
        counts = {
            polarity: len({item["review_key"] for item in theme_details if item["polarity"] == polarity})
            for polarity in ("negative", "positive", "mixed", "unclear")
        }
        review_count = len({item["review_key"] for item in theme_details})
        category_summary.append(
            {
                "theme": theme_rule["theme"],
                "severity": theme_rule["severity"],
                "negative_reviews": counts["negative"],
                "positive_reviews": counts["positive"],
                "mixed_reviews": counts["mixed"],
                "unclear_reviews": counts["unclear"],
                "reviews_with_theme": review_count,
                "sample_share_pct": round(review_count * 100 / len(sample_review_keys), 1)
                if sample_review_keys
                else 0.0,
            }
        )
    category_summary.sort(
        key=lambda item: (item["negative_reviews"], item["severity"] == "Critical", item["theme"]),
        reverse=True,
    )

    phrase_groups: dict[tuple[str, str], list[set[str]]] = {}
    for (theme, normalized_phrase, _review_key), item in phrase_review_polarities.items():
        phrase_groups.setdefault((theme, normalized_phrase), []).append(item["labels"])
    phrase_summary: list[dict[str, Any]] = []
    for (theme, normalized_phrase), label_sets in phrase_groups.items():
        labels_by_review = [_aggregate_polarity(labels) for labels in label_sets]
        phrase = phrase_display[(theme, normalized_phrase)]
        phrase_summary.append(
            {
                "theme": theme,
                "phrase": phrase,
                "negative_reviews": labels_by_review.count("negative"),
                "positive_reviews": labels_by_review.count("positive"),
                "mixed_reviews": labels_by_review.count("mixed"),
                "unclear_reviews": labels_by_review.count("unclear"),
                "reviews": len(labels_by_review),
            }
        )
    phrase_summary.sort(
        key=lambda item: (item["negative_reviews"], item["positive_reviews"], item["phrase"].casefold()),
        reverse=True,
    )
    details.sort(key=lambda item: (item["review_date"], item["theme"]), reverse=True)
    return category_summary, phrase_summary, details
