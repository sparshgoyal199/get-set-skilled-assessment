import re

from services.company_matcher import match_companies, split_safe_sentences
from services.sentiment import isolate_company_sentences

# Ordered by specificity so clear domain events are caught before broader ones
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

# Priority order matters: "denied" MUST be checked before "rumour"
# (e.g., n014 says "denied that it is in talks" -> must be denied, not rumour!)
_DENIED_RE = re.compile(
    r"\b(?:denied|denies|deny|baseless|refuted|ruled\s+out|not\s+in\s+talks|no\s+plans\s+to)\b",
    re.I,
)
_RUMOUR_RE = re.compile(
    r"\b(?:may\s+\w+|might|could|in\s+talks|reportedly|rumours?|rumors?|speculation|people\s+familiar|sources?\s+said|unconfirmed)\b",
    re.I,
)


def classify_event_type(text: str) -> str:
    """Map isolated company text into one of the 8 allowed event_type labels."""
    for event_type, patterns in _EVENT_RULES:
        if any(pat.search(text) for pat in patterns):
            return event_type
    return "other"


def classify_status(text: str) -> str:
    """Determine whether the event is confirmed, a rumour, or denied."""
    if _DENIED_RE.search(text):
        return "denied"
    if _RUMOUR_RE.search(text):
        return "rumour"
    return "confirmed"


def extract_company_event_labels(article: dict, companies: list[dict]) -> list[dict]:
    """
    Standalone Difficulty #1 output for one active article.
    Returns per-company {"ticker", "article_id", "event_type", "status", "date", "text"}.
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

    # Also include headline context only when single-company, or sentences/clauses mentioning the company
    safe_headline = " ".join(split_safe_sentences(headline))
    event_date = str(article.get("published_at", ""))[:10]

    results: list[dict] = []
    for company in matched_companies:
        ticker = company["ticker"]
        comp_sentences = owned_body.get(ticker) or body_sentences
        comp_text = " ".join(comp_sentences)

        # If only 1 company matched, headline often carries extra clues (e.g. "may buy", "denies")
        full_context = f"{safe_headline} {comp_text}".strip() if len(matched_companies) == 1 else comp_text

        results.append(
            {
                "ticker": ticker,
                "article_id": article["id"],
                "event_type": classify_event_type(full_context),
                "status": classify_status(full_context),
                "date": event_date,
                "text": full_context,  # passed to Difficulty #2 (value) & #3 (merging) next
            }
        )

    return results