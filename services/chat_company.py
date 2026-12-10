from difflib import SequenceMatcher
import re

_CHAT_STOPWORDS = {
    "what", "happened", "news", "events", "timeline", "sentiment", "good", "bad",
    "positive", "negative", "neutral", "mixed", "compare", "between", "versus",
    "delete", "remove", "clear", "articles", "article", "data", "about", "company",
    "companies", "shares", "share", "stock", "tell", "show", "give", "please",
    "which", "both", "this", "that", "them", "they", "there", "these", "those",
    "with", "from", "have", "more", "info", "details", "update", "updates", "kya",
    "hua", "hai", "hain", "achha", "bura", "kaise", "kaisa", "hatao", "batao",
}

_TARGET_PHRASE_RE = re.compile(
    r"\b(?:happened\s+to|about|for|delete|remove|compare)\s+(?:the\s+)?([a-z0-9]+)\b",
    re.IGNORECASE,
)


def _mask(text: str, pattern: re.Pattern[str]) -> tuple[str, bool]:
    found = False

    def _repl(m: re.Match[str]) -> str:
        nonlocal found
        found = True
        return " " * (m.end() - m.start())

    return pattern.sub(_repl, text), found


def _looks_like_unknown_company(remaining_text: str) -> bool:
    words = remaining_text.split()
    for w in words[1:]:
        clean = re.sub(r"[^a-zA-Z]", "", w)
        if len(clean) >= 2 and clean[0].isupper() and clean.lower() not in _CHAT_STOPWORDS:
            return True

    for m in _TARGET_PHRASE_RE.finditer(remaining_text):
        word = m.group(1).lower()
        if len(word) >= 2 and word not in _CHAT_STOPWORDS and word not in {"it", "one"}:
            return True

    return False


def find_companies_in_message(
    message: str,
    companies: list[dict],
) -> tuple[list[str], list[str], bool]:
    """Returns: (resolved_tickers, ambiguous_candidates, has_unknown_company)."""
    tickers: list[str] = []
    ambiguous_candidates: list[str] = []
    remaining = message

    alias_to_tickers: dict[str, list[str]] = {}
    for c in companies:
        for alias in c.get("aliases", []):
            key = alias.strip().lower()
            if key:
                alias_to_tickers.setdefault(key, []).append(c["ticker"])

    # Pass 1: Exact full name & ticker (longest first)
    exact_patterns: list[tuple[str, re.Pattern[str]]] = []
    for c in companies:
        exact_patterns.append((c["ticker"], re.compile(rf"\b{re.escape(c['name'])}\b", re.I)))
        exact_patterns.append((c["ticker"], re.compile(rf"\b{re.escape(c['ticker'])}\b", re.I)))
    exact_patterns.sort(key=lambda x: len(x[1].pattern), reverse=True)

    for ticker, pat in exact_patterns:
        remaining, hit = _mask(remaining, pat)
        if hit and ticker not in tickers:
            tickers.append(ticker)

    # Pass 2: Exact aliases
    for alias, cand_tickers in sorted(alias_to_tickers.items(), key=lambda x: len(x[0]), reverse=True):
        pat = re.compile(rf"\b{re.escape(alias)}\b", re.I)
        remaining, hit = _mask(remaining, pat)
        if not hit:
            continue
        if len(cand_tickers) == 1:
            if cand_tickers[0] not in tickers:
                tickers.append(cand_tickers[0])
        else:
            # Option 1: always keep ALL candidates for that ambiguous alias
            for t in cand_tickers:
                if t not in ambiguous_candidates:
                    ambiguous_candidates.append(t)

    # Pass 3: Fuzzy typo fallback
    for tok in re.findall(r"[a-zA-Z]{4,}", remaining):
        low = tok.lower()
        if low in _CHAT_STOPWORDS:
            continue

        best_score = 0.0
        best_tickers: list[str] = []

        for alias, cand_tickers in alias_to_tickers.items():
            score = SequenceMatcher(None, low, alias).ratio()
            if score > best_score:
                best_score, best_tickers = score, cand_tickers

        for c in companies:
            score = SequenceMatcher(None, low, c["name"].lower()).ratio()
            if score > best_score:
                best_score, best_tickers = score, [c["ticker"]]

        if best_score >= 0.78:
            remaining, _ = _mask(remaining, re.compile(rf"\b{re.escape(tok)}\b", re.I))
            if len(best_tickers) == 1 and best_tickers[0] not in tickers:
                tickers.append(best_tickers[0])
            elif len(best_tickers) > 1:
                for t in best_tickers:
                    if t not in ambiguous_candidates:
                        ambiguous_candidates.append(t)

    has_unknown = False if (tickers or ambiguous_candidates) else _looks_like_unknown_company(remaining)
    return tickers, ambiguous_candidates, has_unknown