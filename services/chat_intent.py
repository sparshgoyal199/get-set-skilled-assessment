from difflib import SequenceMatcher
import re

_CORE_INTENT_WORDS = {
    "delete", "remove", "erase", "purge",
    "compare", "versus",
    "sentiment", "positive", "negative", "neutral", "mixed",
    "timeline", "happened", "events", "updates",
}

_DELETE_RE = re.compile(
    r"\b(?:delete|remove|erase|wipe|clear|purge|hatao|hata\s+do|mita\s+do|saaf\s+karo)\b",
    re.IGNORECASE,
)

_COMPARE_RE = re.compile(
    r"\b(?:compare|vs\.?|versus|difference|better\s+than|tulna|behtar)\b",
    re.IGNORECASE,
)

_SENTIMENT_RE = re.compile(
    r"\b(?:"
    r"sentiment|positive|negative|neutral|mixed|mood|tone|favorable|favourable|"
    r"good\s+or\s+bad|bad\s+or\s+good|is\s+it\s+good|is\s+it\s+bad|"
    r"achha|accha|bura|kaisa|kaisi|fayda|nuksan"
    r")\b",
    re.IGNORECASE,
)

_TIMELINE_RE = re.compile(
    r"\b(?:"
    r"what\s+happened|happened|timeline|events?|news|update|updates|"
    r"story|stories|details|summary|tell\s+me\s+about|"
    r"kya\s+hua|khabar|taaza|chal\s+raha|batao"
    r")\b",
    re.IGNORECASE,
)

_VAGUE_RE = re.compile(
    r"^\s*(?:help|what|huh|explain|more|tell\s+me\s+more)\s*[?!.]*\s*$",
    re.IGNORECASE,
)

def is_vague_message(message: str) -> bool:
    return bool(_VAGUE_RE.match(message or ""))

def _expand_typos(message: str, threshold: float = 0.82) -> str:
    """Append canonical intent keywords for any misspelled words (e.g., 'sentimnt' -> 'sentiment')."""
    extras: list[str] = []
    for tok in re.findall(r"[a-zA-Z]{5,}", message):
        low = tok.lower()
        if low in _CORE_INTENT_WORDS:
            continue
        best_word = None
        best_score = 0.0
        for target in _CORE_INTENT_WORDS:
            score = SequenceMatcher(None, low, target).ratio()
            if score > best_score:
                best_score = score
                best_word = target
        if best_word and best_score >= threshold:
            extras.append(best_word)

    return f"{message} {' '.join(extras)}".strip() if extras else message


def detect_intent(
    message: str,
    num_tickers: int,
    has_explicit_company: bool = True,
) -> str:
    """
    Determine intent in strict priority order:
    delete > compare > clarify (if missing context) > sentiment > timeline.
    """
    if _VAGUE_RE.match(message or ""):
        return "clarify"

    enriched = _expand_typos(message or "")

    # 1. Delete always takes top priority (e.g., "Remove Kovrin's bad news")
    if _DELETE_RE.search(enriched):
        return "delete" if num_tickers >= 1 else "clarify"

    # 2. Compare (2+ companies, or explicit compare words)
    if num_tickers >= 2:
        return "compare"
    if _COMPARE_RE.search(enriched):
        # User asked to compare, but we only have 0 or 1 company -> ask for the 2nd company
        return "clarify"

    # 3. Need at least 1 company to answer sentiment or timeline
    if num_tickers == 0:
        return "clarify"

    # 4. Sentiment before timeline (so "is the news good or bad?" -> sentiment, not timeline)
    if _SENTIMENT_RE.search(enriched):
        return "sentiment"

    # 5. Timeline (explicit cues OR user named a company like "Kovrin Motors?")
    if _TIMELINE_RE.search(enriched) or has_explicit_company:
        return "timeline"

    return "clarify"