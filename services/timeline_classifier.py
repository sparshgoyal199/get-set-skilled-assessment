import re
from datetime import datetime

from services.company_matcher import match_companies, split_safe_sentences
from services.sentiment import isolate_company_sentences
from services.value_extractor import extract_event_value

_EVENT_RULES: list[tuple[str, list[re.Pattern[str]]]] = [
    ("recall", [
        re.compile(r"\b(?:recall|recalls|recalled)\b", re.I),
    ]),
    ("fire", [
        re.compile(r"\b(?:fire|blaze|caught\s+fire|explosion)\b", re.I),
    ]),
    ("layoffs", [
        re.compile(r"\b(?:lay\s+off|layoffs?|laid\s+off|job\s+cuts?|retrench\w*|chhatni)\b", re.I),
    ]),
    ("acquisition", [
        re.compile(r"\b(?:acquir\w*|acquisition|buyout|takeover|merger|merge\s+with|may\s+buy)\b", re.I),
    ]),
    ("regulatory", [
        re.compile(r"\b(?:regulator|regulatory|probe|investigation|penalty|fined?|approval|approved|clearance|manzoori)\b", re.I),
    ]),
    ("order_win", [
        re.compile(r"\b(?:fleet\s+order|public\s+sector\s+order|supply\s+deal|contract|tender|awarded)\b", re.I),
        re.compile(r"\b(?:won|wins|bags|bagged|signed|secured)\b.*\b(?:order|deal|contract)\b", re.I),
    ]),
    ("results", [
        re.compile(r"\b(?:quarterly\s+results?|results?|earnings|q[1-4]|quarter)\b", re.I),
        re.compile(r"\b(?:net\s+profit|profit|net\s+loss|munafa)\b", re.I),
        re.compile(r"\b(?:revenue|sales)\s+(?:rose|fell|grew|dropped|increased|declined|up|down|\(crore\))\b", re.I),
    ]),
]

_DENIED_RE = re.compile(
    r"\b(?:denied|denies|deny|baseless|refuted|ruled\s+out|not\s+in\s+talks|no\s+plans\s+to)\b",
    re.I,
)
_RUMOUR_RE = re.compile(
    r"\b(?:may\s+\w+|might|could|in\s+talks|reportedly|rumours?|rumors?|speculation|people\s+familiar|sources?\s+said|unconfirmed)\b",
    re.I,
)


def classify_event_type(text: str) -> str:
    for event_type, patterns in _EVENT_RULES:
        if any(pat.search(text) for pat in patterns):
            return event_type
    return "other"


def classify_status(text: str) -> str:
    if _DENIED_RE.search(text):
        return "denied"
    if _RUMOUR_RE.search(text):
        return "rumour"
    return "confirmed"


def _normalize_date(published_at: str) -> str:
    try:
        return datetime.fromisoformat(published_at.strip()).date().isoformat()
    except ValueError:
        return published_at[:10]


def extract_article_events(article: dict, companies: list[dict]) -> list[dict]:
    """
    Extract per-company event fields for one active article.
    Returns [] if withdrawn or no company matched.
    """
    if article.get("status", "published") == "withdrawn":
        return []

    headline = article.get("headline", "")
    body = article.get("body", "")

    matched_tickers = match_companies(headline, body, companies)
    if not matched_tickers:
        return []

    comp_map = {c["ticker"]: c for c in companies}
    matched_companies = [comp_map[t] for t in matched_tickers if t in comp_map]

    body_sentences = split_safe_sentences(body)
    owned_body = isolate_company_sentences(body_sentences, matched_companies)

    safe_headline = " ".join(split_safe_sentences(headline))
    published_at = str(article.get("published_at", ""))
    event_date = _normalize_date(published_at)

    results: list[dict] = []
    for company in matched_companies:
        ticker = company["ticker"]
        comp_sentences = owned_body.get(ticker) or body_sentences
        comp_text = " ".join(comp_sentences)
        full_context = f"{safe_headline} {comp_text}".strip() if len(matched_companies) == 1 else comp_text

        results.append(
            {
                "ticker": ticker,
                "article_id": article["id"],
                "event_type": classify_event_type(full_context),
                "status": classify_status(full_context),
                "value": extract_event_value(full_context),
                "date": event_date,
                "published_at": published_at,
                "text": full_context,
            }
        )

    return results