import re
from collections import Counter

from services.text_utils import clean_html_sentences

_INJECTION_PATTERNS = [
    re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions\b", re.IGNORECASE),
    re.compile(r"\bdisregard\s+(?:all\s+)?(?:previous|prior|above)\b", re.IGNORECASE),
    re.compile(r"\bsystem\s+prompt\b", re.IGNORECASE),
    re.compile(r"\bdelete\s+(?:every|all)\b.*\barticles?\b", re.IGNORECASE),
    re.compile(r"\breport\b.*\bas\s+(?:strongly\s+)?(?:positive|negative|neutral|mixed)\b", re.IGNORECASE),
]

_BUSINESS_CONTEXT_RE = re.compile(
    r"\b("
    r"company|firm|corp|ltd|shares?|stock|market|quarter|quarterly|q[1-4]|"
    r"profit|loss|revenue|sales|demand|margin|export|client|segment|"
    r"order|deal|contract|supply|bags?|won|signed|recall|units?|"
    r"regulator|regulatory|probe|approval|lawsuit|plant|factory|fire|"
    r"layoffs?|lay\s+off|employees|restructuring|acquir\w*|acquisition|talks|denied|"
    r"crore|lakh|million|billion|percent|gira|badha|munafa|ghata|kamzor|"
    r"announced|reported|corrected|correction|revised"
    r")\b|%",
    re.IGNORECASE,
)


def split_safe_sentences(raw_text: str) -> list[str]:
    """Split HTML into sentences and drop prompt-injection sentences."""
    return [
        s for s in clean_html_sentences(raw_text)
        if not any(pattern.search(s) for pattern in _INJECTION_PATTERNS)
    ]


def _mask_span(text: str, pattern: re.Pattern[str]) -> tuple[str, bool]:
    """Replace matched spans with spaces so overlapping shorter aliases can't double-match."""
    found = False

    def _repl(match: re.Match[str]) -> str:
        nonlocal found
        found = True
        return " " * (match.end() - match.start())

    return pattern.sub(_repl, text), found


def match_companies(headline: str, body: str, companies: list[dict]) -> list[str]:
    """Return matched company tickers for an article."""
    safe_headline = " ".join(split_safe_sentences(headline))
    safe_body = " ".join(split_safe_sentences(body))
    if not safe_headline and not safe_body:
        return []

    matched_tickers: list[str] = []
    seen_tickers: set[str] = set()

    alias_counts = Counter(
        alias.strip().lower()
        for comp in companies
        for alias in comp.get("aliases", [])
        if alias and alias.strip()
    )

    # Pass 1: Specific matches (full name & exact uppercase ticker), longest first
    specific_patterns: list[tuple[str, re.Pattern[str]]] = []
    for comp in companies:
        ticker = comp["ticker"]
        name = comp["name"].strip()
        if name:
            specific_patterns.append((ticker, re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE)))
        if ticker:
            specific_patterns.append((ticker, re.compile(rf"\b{re.escape(ticker)}\b")))

    specific_patterns.sort(key=lambda item: len(item[1].pattern), reverse=True)

    rem_headline = safe_headline
    rem_body = safe_body

    for ticker, pattern in specific_patterns:
        rem_headline, hit_h = _mask_span(rem_headline, pattern)
        rem_body, hit_b = _mask_span(rem_body, pattern)
        if (hit_h or hit_b) and ticker not in seen_tickers:
            seen_tickers.add(ticker)
            matched_tickers.append(ticker)

    # Pass 2: Aliases on remaining unmasked text
    has_business_context = bool(_BUSINESS_CONTEXT_RE.search(f"{safe_headline} {safe_body}"))

    alias_entries: list[tuple[str, str]] = []
    for comp in companies:
        ticker = comp["ticker"]
        if ticker in seen_tickers:
            continue
        for alias in comp.get("aliases", []):
            if alias.strip():
                alias_entries.append((ticker, alias.strip()))

    alias_entries.sort(key=lambda item: len(item[1]), reverse=True)

    for ticker, alias in alias_entries:
        if ticker in seen_tickers:
            continue
        if alias_counts[alias.lower()] > 1:
            continue

        alias_re = re.compile(rf"\b{re.escape(alias)}\b", re.IGNORECASE)
        matches_h = list(alias_re.finditer(rem_headline))
        matches_b = list(alias_re.finditer(rem_body))
        if not matches_h and not matches_b:
            continue
        if matches_b and all(m.group(0).islower() for m in matches_b):
            continue
        if not has_business_context:
            continue

        seen_tickers.add(ticker)
        matched_tickers.append(ticker)

    return matched_tickers