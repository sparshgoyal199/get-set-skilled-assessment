import re
from datetime import date

_STOPWORDS = {
    "the", "and", "for", "that", "with", "from", "this", "said", "will", "over",
    "after", "into", "its", "was", "are", "not", "has", "have", "been", "also",
    "more", "than", "about", "any", "all", "such", "their", "they", "which",
    "syndicated", "report", "reports", "reported", "earlier", "company", "firm",
    "announced", "calling", "people", "familiar", "matter", "segment", "story",
}

_CORRECTION_OR_DENIAL_RE = re.compile(
    r"\b(?:correction|corrected|revised|not\s+\d|denied|denies|baseless|refuted)\b",
    re.IGNORECASE,
)

_STATUS_RANK = {"rumour": 1, "confirmed": 2, "denied": 3}


def _normalize_token(word: str) -> str:
    if len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _company_stop_tokens(company: dict) -> set[str]:
    tokens: set[str] = set()
    for part in [company.get("name", ""), company.get("ticker", ""), *company.get("aliases", [])]:
        for word in re.findall(r"[a-z]+", part.lower()):
            tokens.add(_normalize_token(word))
    return tokens


def _content_tokens(text: str, company_tokens: set[str]) -> set[str]:
    tokens: set[str] = set()
    for word in re.findall(r"[a-z]+", text.lower()):
        norm = _normalize_token(word)
        if len(norm) >= 3 and norm not in _STOPWORDS and norm not in company_tokens:
            tokens.add(norm)
    return tokens


def _days_apart(date_a: str, date_b: str) -> int:
    try:
        return abs((date.fromisoformat(date_a) - date.fromisoformat(date_b)).days)
    except ValueError:
        return 9999


def _should_merge(existing: dict, incoming: dict, max_days: int = 7) -> bool:
    # 1. Must be same company and same event_type
    if existing["event_type"] != incoming["event_type"]:
        return False

    # 2. Must be close in time
    if _days_apart(existing["date"], incoming["date"]) > max_days:
        return False

    # 3. Topic similarity check (using Overlap Coefficient = |A & B| / min(|A|, |B|))
    tokens_a = existing["_tokens"]
    tokens_b = incoming["_tokens"]
    if not tokens_a or not tokens_b:
        return False

    shared = len(tokens_a & tokens_b)
    overlap_ratio = shared / min(len(tokens_a), len(tokens_b))

    if overlap_ratio >= 0.30:
        return True

    # Corrections/denials can be very short ("Kovrin correction..."), so 1 shared topic token suffices
    if _CORRECTION_OR_DENIAL_RE.search(incoming["text"]) and shared >= 1:
        return True

    return False


def merge_company_events(
    extractions: list[dict],
    companies: list[dict],
) -> dict[str, list[dict]]:
    """
    Input: list of per-(company, article) extractions from Difficulty #1 + #2:
      {"ticker", "article_id", "event_type", "status", "value", "date", "published_at", "text"}
    Output: {ticker: [{"event_type", "status", "value", "date", "article_ids"}, ...]}
    """
    comp_map = {c["ticker"]: c for c in companies}
    company_tokens_map = {t: _company_stop_tokens(c) for t, c in comp_map.items()}

    # Sort chronologically so original date comes first and later corrections/denials win
    ordered = sorted(
        extractions,
        key=lambda x: (x.get("published_at") or x["date"], x["article_id"]),
    )

    events_by_ticker: dict[str, list[dict]] = {}

    for item in ordered:
        ticker = item["ticker"]
        comp_tokens = company_tokens_map.get(ticker, set())
        enriched = {
            **item,
            "_tokens": _content_tokens(item.get("text", ""), comp_tokens),
        }

        bucket = events_by_ticker.setdefault(ticker, [])
        target_event = None
        for existing in bucket:
            if _should_merge(existing, enriched):
                target_event = existing
                break

        if target_event is None:
            bucket.append(
                {
                    "event_type": item["event_type"],
                    "status": item["status"],
                    "value": item.get("value"),
                    "date": item["date"],  # keep earliest reporting date
                    "article_ids": [item["article_id"]],
                    "_tokens": set(enriched["_tokens"]),
                }
            )
        else:
            # Merge incoming article into existing event
            if item["article_id"] not in target_event["article_ids"]:
                target_event["article_ids"].append(item["article_id"])

            if item.get("value") is not None:
                target_event["value"] = item["value"]

            if _STATUS_RANK.get(item["status"], 0) > _STATUS_RANK.get(target_event["status"], 0):
                target_event["status"] = item["status"]

            target_event["_tokens"].update(enriched["_tokens"])

    # Strip internal _tokens field before returning
    return {
        ticker: [
            {
                "event_type": ev["event_type"],
                "status": ev["status"],
                "value": ev["value"],
                "date": ev["date"],
                "article_ids": ev["article_ids"],
            }
            for ev in events
        ]
        for ticker, events in events_by_ticker.items()
    }