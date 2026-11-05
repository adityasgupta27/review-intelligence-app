from __future__ import annotations

from functools import lru_cache
from typing import Any


MODEL_NAME = "airzipm/sentiment-analysis-muril-v2"
MODEL_LABELS = {
    "LABEL_0": "negative",
    "LABEL_1": "neutral",
    "LABEL_2": "positive",
}


class SentimentModelError(RuntimeError):
    """A local model loading or inference error."""


@lru_cache(maxsize=1)
def _classifier():
    try:
        from transformers import pipeline
    except ImportError as exc:
        raise SentimentModelError(
            "The local sentiment model needs the packages in requirements.txt. "
            "Install them, then restart the app."
        ) from exc

    try:
        return pipeline(
            "text-classification",
            model=MODEL_NAME,
            tokenizer=MODEL_NAME,
            device=-1,
        )
    except Exception as exc:
        raise SentimentModelError(
            "Could not load the local Hindi/Hinglish sentiment model. "
            "Check your internet connection for its first download and try again. "
            f"Details: {exc}"
        ) from exc


def _canonical_label(label: str) -> str:
    normalized = str(label).strip().upper().replace(" ", "_")
    if normalized in MODEL_LABELS:
        return MODEL_LABELS[normalized]
    lowered = normalized.lower()
    if "negative" in lowered:
        return "negative"
    if "positive" in lowered:
        return "positive"
    if "neutral" in lowered:
        return "neutral"
    return "unknown"


def classify_texts(texts: list[str]) -> list[dict[str, Any]]:
    if not texts:
        return []
    try:
        results = _classifier()(
            [str(text)[:2000] for text in texts],
            batch_size=8,
            truncation=True,
            max_length=128,
        )
    except SentimentModelError:
        raise
    except Exception as exc:
        raise SentimentModelError(f"Sentiment analysis failed: {exc}") from exc

    output: list[dict[str, Any]] = []
    for result in results:
        output.append(
            {
                "sentiment": _canonical_label(result.get("label", "")),
                "score": float(result.get("score", 0.0)),
            }
        )
    return output
