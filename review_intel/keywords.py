from __future__ import annotations

import re
from typing import Any, Iterable


_POSITIVE_RAW = """
good, great, excellent, amazing, awesome, fantastic, wonderful, outstanding, exceptional, superb, brilliant, fabulous, perfect, impressive, satisfactory, satisfied, happy, delighted, pleased, recommend, recommended, highly recommended, worth it, value for money, best service, best experience, great experience, wonderful experience, positive experience, pleasant experience, hassle-free, stress-free, exceeded expectations, professional, experienced, skilled, trained, qualified, certified, verified, trustworthy, reliable, responsible, caring, loving, friendly, patient, attentive, compassionate, dedicated, hardworking, sincere, gentle, polite, well-behaved, well-mannered, hygienic, punctual, dependable, supportive, capable, competent, efficient, knowledgeable, baby-friendly, child-friendly, newborn care, infant care, excellent childcare, good childcare, safe handling, careful handling, quality care, good with babies, good with children, handles baby well, feeding support, diaper changing, first aid trained, CPR trained, trustworthy service, background verified, background checked, police verified, identity verified, thoroughly screened, transparent, honest, secure, professional service, quality service, reliable service, prompt service, efficient service, quick service, seamless service, smooth process, easy process, well-managed, organised, responsive, cooperative, helpful, supportive team, helpful team, good communication, clear communication, quick response, prompt response, timely response, excellent coordination, quick placement, fast placement, successful placement, timely placement, perfect match, good match, suitable candidate, right candidate, suitable nanny, replacement provided, quick replacement, immediate replacement, multiple options, quality candidates, successful hiring, hassle-free hiring, helpful support, excellent support, responsive support, customer-friendly, helpful staff, polite staff, professional staff, quick resolution, issue resolved, complaint resolved, good follow-up, proactive communication, reasonable price, affordable, economical, budget-friendly, fairly priced, transparent pricing, fair pricing, no hidden charges, reasonable charges, refund received, quick refund, full refund, timely refund, refund processed, money returned, easy cancellation, punctual, on time, always on time, timely, consistent attendance, regular attendance, never late, stable caregiver, reliable staff, bahut achha, bahut accha, bohot achha, bohot accha, achhi service, acchi service, bahut badhiya, bohot badhiya, shandaar service, zabardast service, paisa vasool, bharosemand, bharosa kar sakte hain, samay par, time par, bahut helpful, kaafi professional, achha experience, acha experience, bahut satisfied, khush hain, dil se recommend, bachche ka achha khayal, bahut caring, bahut responsible, koi dikkat nahi, koi problem nahi
"""

_NEGATIVE_RAW = """
bad, worst, poor, terrible, horrible, pathetic, awful, disgusting, disappointing, dissatisfied, unsatisfied, unhappy, frustrated, frustrating, irritating, useless, worthless, unacceptable, below average, bad experience, worst experience, terrible experience, horrible experience, poor service, worst service, pathetic service, unreliable, unprofessional, incompetent, careless, irresponsible, avoid, never recommend, not recommended, do not recommend, highly disappointed, waste of money, waste of time, not worth it, regret, never again, stay away, scam, scams, scammed, scammer, fraud, fraudster, fraudulent, fake, fake company, fake profile, fake reviews, cheating, cheated, cheater, deceived, deception, dishonest, dishonesty, misleading, misled, false promises, false commitment, false claims, false advertising, con, conman, ripoff, loot, looted, robbed, robbery, money trap, unethical, shady, suspicious, untrustworthy, malpractice, duped, dhokha, dhokebaaz, dhokha diya, paise kha gaye, loot liya, fraud kiya, bewakoof banaya, refund, refund pending, refund delayed, refund denied, refund refused, refund rejected, refund not received, no refund, refused refund, partial refund, money not returned, money not refunded, payment stuck, payment deducted, amount deducted, double charged, charged twice, overcharged, hidden charges, extra charges, unexpected charges, additional charges, advance payment, upfront payment, booking amount, money wasted, financial loss, payment fraud, payment dispute, billing issue, billing fraud, subscription fee, cancellation fee, non-refundable, no money back, money gone, money lost, payment not returned, delayed payment, cheated financially, money taken, money collected, paise wapas nahi, refund nahi mila, paise nahi diye, paise lekar bhaag gaye, advance lekar gayab, paise barbaad, cancel, cancelled, canceled, cancellation, cancellation denied, cancellation refused, cancellation rejected, unable to cancel, cancellation issue, forced subscription, subscription trap, auto-renewal, unwanted renewal, renewal charges, hidden subscription, contract trap, termination refused, unsubscribe, no-show, didn't show up, did not show up, never showed up, never arrived, never came, failed to arrive, did not turn up, didn't turn up, stopped coming, stopped showing up, disappeared, vanished, went missing, ran away, absconded, absconding, abandoned, abandoned the baby, abandoned the child, left suddenly, left abruptly, left without notice, left midway, quit suddenly, stopped responding, unreachable, phone switched off, blocked my number, ghosted, nanny left, maid left, caregiver left, nanny ran away, maid ran away, caregiver ran away, nanny disappeared, maid disappeared, inexperienced, untrained, unqualified, uncertified, incapable, negligent, negligence, unskilled, poorly trained, unsuitable, unfit, unhygienic, dirty, rude, arrogant, disrespectful, lazy, inattentive, ignorant, uncooperative, impatient, aggressive, bad attitude, poor attitude, lack of experience, lack of knowledge, no childcare skills, cannot handle baby, unable to handle baby, doesn't know how to handle baby, careless handling, rough handling, improper handling, unsafe, safety issue, safety concern, dangerous, danger, child endangerment, abuse, abusive, abused, mistreatment, mistreated, mishandling, physical abuse, verbal abuse, inappropriate behaviour, suspicious behaviour, theft, stealing, stolen, missing items, child unattended, baby unattended, left baby alone, left child alone, sleeping on duty, baby injured, child injured, injury, accident, unsafe environment, privacy violation, no background check, not verified, fake identity, identity mismatch, criminal record, risk to child, risk to baby, poor service, no service, service not provided, service not delivered, service failure, placement failure, no placement, delayed placement, no candidate, no nanny, no babysitter, no caregiver, unsuitable candidate, wrong candidate, bad candidate, poor matching, false assurance, empty promises, commitment not fulfilled, failed commitment, incomplete service, no backup, no replacement, replacement denied, replacement refused, replacement delayed, replacement unavailable, replacement not provided, repeated replacements, frequent changes, no continuity, mismanagement, no accountability, no responsibility, no response, no reply, ignored, unanswered, not answering, not picking calls, calls ignored, messages ignored, unresponsive, poor support, pathetic support, useless support, no customer support, no customer care, no resolution, unresolved complaint, complaint ignored, no follow-up, delayed response, rude staff, arrogant staff, unhelpful staff, manager not responding, blocked me, disconnected call, no communication, poor communication, passing responsibility, nobody answers, nobody picks up, replacement unavailable, no backup, unsuitable replacement, wrong replacement, nanny changed, caregiver changed, changed without notice, high turnover, inconsistent caregiver, caregiver quit, nanny quit, worker left, salary dispute, false advertisement, misleading advertisement, fake promises, promised but not delivered, guaranteed replacement, hidden conditions, terms not disclosed, inaccurate profile, exaggerated claims, fake experience, fake qualification, fake documents, unverified candidate, not as advertised, not as promised, expensive, overpriced, costly, unreasonable price, exorbitant, poor value, high commission, high platform fee, unnecessary charges, additional payment, extra payment, extra money demanded, double payment, hidden fee, price mismatch, charges not disclosed, unfair pricing, excessive charges, app not working, app crash, app crashing, login problem, unable to login, OTP issue, blank screen, app stuck, booking failed, payment failed, technical issue, bugs, glitch, error, profile not loading, data missing, incorrect records, app useless, server down, slow app, account blocked, unable to book, unable to get refund, bekaar, bakwas, ghatiya, faltu, paise waste, service nahi mili, koi response nahi, phone nahi uthate, call nahi karte, jawab nahi dete, nanny bhaag gayi, maid bhaag gayi, nanny gayab, maid gayab, bharosa mat karna, bharose ke layak nahi, bilkul bekaar, bahut kharab, bahut bura experience, ghatiya service, bakwas service, paise loot liye, advance lekar bhaag gaye, koi madad nahi, koi support nahi, kaam nahi hua, jhoothe waade, jhooth bola, galat information, time waste, bilkul useless, mat lena service, kabhi mat lena, avoid karo, paisa doob gaya
"""


def _split_terms(raw: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(term.strip() for term in raw.replace("\n", " ").split(",") if term.strip()))


POSITIVE_KEYWORDS = _split_terms(_POSITIVE_RAW)
NEGATIVE_KEYWORDS = _split_terms(_NEGATIVE_RAW)
LANGUAGE_LABELS = ("English", "Hindi", "Hinglish")

_HINGLISH_MARKERS = tuple(
    _split_terms(
        """
        bahut achha, bahut accha, bohot achha, bohot accha, achhi service, acchi service,
        bahut badhiya, bohot badhiya, shandaar service, zabardast service, paisa vasool,
        bharosemand, bharosa kar sakte hain, samay par, time par, bahut helpful,
        kaafi professional, achha experience, acha experience, bahut satisfied, khush hain,
        dil se recommend, bachche ka achha khayal, bahut caring, bahut responsible,
        koi dikkat nahi, koi problem nahi, bekaar, bakwas, ghatiya, faltu, paise waste,
        service nahi mili, koi response nahi, phone nahi uthate, call nahi karte,
        jawab nahi dete, nanny bhaag gayi, maid bhaag gayi, nanny gayab, maid gayab,
        bharosa mat karna, bharose ke layak nahi, bilkul bekaar, bahut kharab,
        bahut bura experience, ghatiya service, bakwas service, paise loot liye,
        advance lekar bhaag gaye, koi madad nahi, koi support nahi, kaam nahi hua,
        jhoothe waade, jhooth bola, galat information, time waste, bilkul useless,
        mat lena service, kabhi mat lena, avoid karo, paisa doob gaya, dhokha,
        dhokebaaz, dhokha diya, paise kha gaye, loot liya, fraud kiya,
        bewakoof banaya
        """
    )
)

_SPACE_OR_PUNCTUATION = re.compile(r"[^a-z0-9\u0900-\u097f']+", re.IGNORECASE)
_DEVANAGARI = re.compile(r"[\u0900-\u097f]")
_LATIN = re.compile(r"[a-z]", re.IGNORECASE)


def normalize_keyword_text(text: str) -> str:
    """Normalize punctuation and spacing so keyword matching is case-insensitive."""
    normalized = str(text or "").casefold().replace("’", "'").replace("‘", "'")
    normalized = _SPACE_OR_PUNCTUATION.sub(" ", normalized)
    return " ".join(normalized.split())


def _unique_reviews(reviews: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for review in reviews:
        text = str(review.get("review_text") or "")
        review_id = review.get("review_id")
        identity = (
            ("id", str(review_id))
            if review_id is not None and str(review_id).strip()
            else ("content", "|".join((normalize_keyword_text(text), str(review.get("rating") or ""), str(review.get("review_date") or ""))))
        )
        if identity in seen:
            continue
        seen.add(identity)
        unique.append(review)
    return unique


def detect_review_language(review: dict[str, Any]) -> str:
    """Group English country feeds together and heuristically label Hindi/Hinglish text."""
    normalized = normalize_keyword_text(str(review.get("review_text") or ""))
    has_devanagari = bool(_DEVANAGARI.search(normalized))
    has_latin = bool(_LATIN.search(normalized))
    if has_devanagari and has_latin:
        return "Hinglish"
    if has_devanagari:
        return "Hindi"
    padded_text = f" {normalized} "
    if any(f" {normalize_keyword_text(marker)} " in padded_text for marker in _HINGLISH_MARKERS):
        return "Hinglish"
    # Regional source feeds (India, US and UK) all map to this one content-language group.
    return "English"


def count_curated_keywords(reviews: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Count distinct saved reviews matching every supplied positive/negative phrase."""
    unique_reviews = _unique_reviews(reviews)
    normalized_reviews = [
        (review, normalize_keyword_text(str(review.get("review_text") or "")))
        for review in unique_reviews
    ]
    results: list[dict[str, Any]] = []
    for category, phrases in (("positive", POSITIVE_KEYWORDS), ("negative", NEGATIVE_KEYWORDS)):
        for phrase in phrases:
            normalized_phrase = normalize_keyword_text(phrase)
            padded_phrase = f" {normalized_phrase} "
            language_counts = {label: 0 for label in LANGUAGE_LABELS}
            for review, normalized_text in normalized_reviews:
                if padded_phrase in f" {normalized_text} ":
                    language_counts[detect_review_language(review)] += 1
            results.append(
                {
                    "keyword": phrase,
                    "category": category,
                    "reviews": sum(language_counts.values()),
                    "English": language_counts["English"],
                    "Hindi": language_counts["Hindi"],
                    "Hinglish": language_counts["Hinglish"],
                }
            )
    return results


def search_reviews_by_keyword(
    reviews: Iterable[dict[str, Any]],
    query: str,
) -> list[dict[str, Any]]:
    """Return every distinct saved review containing a word or phrase query."""
    normalized_query = normalize_keyword_text(query)
    if not normalized_query:
        return []
    padded_query = f" {normalized_query} "
    return [
        review
        for review in _unique_reviews(reviews)
        if padded_query in f" {normalize_keyword_text(str(review.get('review_text') or ''))} "
    ]
