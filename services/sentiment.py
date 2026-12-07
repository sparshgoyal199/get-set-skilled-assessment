import re

from services.company_matcher import match_companies, split_safe_sentences

_POS_PATTERNS = [
    re.compile(r"\b(?:record\s+(?:net\s+)?profit|record\s+high|record\s+quarter)\b", re.I),
    re.compile(r"\b(?:profit|revenue|sales|earnings|margin|demand)\s+(?:rose|grew|jumped|surged|increased|up|badha|badhi)\b", re.I),
    re.compile(r"\b(?:strong|steady|healthy|robust|munafa|tezi|majboot|fayda|jeet|manzoori)\b", re.I),
    re.compile(r"\b(?:won|wins|bags|bagged|secured|awarded)\b", re.I),
    re.compile(r"\b(?:approval|approved|boost|breakthrough|expansion|supply\s+deal)\b", re.I),
]

_NEG_PATTERNS = [
    re.compile(r"\b(?:profit|revenue|sales|earnings|shares?|stock)\s+(?:fell|dropped|declined|slumped|tumbled|down|gira|gir\s+gaya|ghata)\b", re.I),
    re.compile(r"\b(?:recall|recalls|recalled|overheating|defect|defective)\b", re.I),
    re.compile(r"\b(?:probe|investigation|penalty|fine|fined|lawsuit|sued|misleading)\b", re.I),
    re.compile(r"\b(?:lost|loss|losses|blow|setback|disruption|halted|stopped)\b", re.I),
    re.compile(r"\b(?:lay\s+off|layoffs?|laid\s+off|fire|explosion|accident|injuries)\b", re.I),
    re.compile(r"\b(?:higher\s+(?:input\s+)?costs?|weak|kamzor|nuksan|ghata|manda|jaanch|chhatni|band)\b", re.I),
]

_NEGATED_NEG_RE = re.compile(r"\b(?:no|not|without|zero)\s+(?:injuries|damage|loss|losses|layoffs?|delays?)\b", re.I)
_CLAUSE_SPLIT_RE = re.compile(r"\s*(?:;|\bwhile\b|\bwhereas\b|\bbut\b)\s*", re.I)


def _sentence_mentions_company(sentence: str, company: dict) -> bool:
    if re.search(rf"\b{re.escape(company['name'])}\b", sentence, re.I):
        return True
    if re.search(rf"\b{re.escape(company['ticker'])}\b", sentence):
        return True
    return any(
        alias.strip() and re.search(rf"\b{re.escape(alias.strip())}\b", sentence, re.I)
        for alias in company.get("aliases", [])
    )


def isolate_company_sentences(sentences: list[str], matched_companies: list[dict]) -> dict[str, list[str]]:
    by_ticker: dict[str, list[str]] = {c["ticker"]: [] for c in matched_companies}
    if not sentences:
        return by_ticker

    if len(matched_companies) == 1:
        by_ticker[matched_companies[0]["ticker"]] = list(sentences)
        return by_ticker

    units: list[str] = []
    for sent in sentences:
        mentioning = [c for c in matched_companies if _sentence_mentions_company(sent, c)]
        if len(mentioning) > 1:
            units.extend(part.strip() for part in _CLAUSE_SPLIT_RE.split(sent) if part.strip())
        else:
            units.append(sent)

    active_ticker: str | None = None
    for unit in units:
        mentioning = [c["ticker"] for c in matched_companies if _sentence_mentions_company(unit, c)]
        if len(mentioning) == 1:
            active_ticker = mentioning[0]
            by_ticker[active_ticker].append(unit)
        elif len(mentioning) > 1:
            for t in mentioning:
                by_ticker[t].append(unit)
        elif active_ticker is not None:
            by_ticker[active_ticker].append(unit)

    return by_ticker


def score_sentence(sentence: str) -> tuple[int, int]:
    cleaned = _NEGATED_NEG_RE.sub(" ", sentence)
    pos = sum(1 for pat in _POS_PATTERNS if pat.search(cleaned))
    neg = sum(1 for pat in _NEG_PATTERNS if pat.search(cleaned))
    return pos, neg


def extract_article_sentiments(article: dict, companies: list[dict]) -> list[dict]:
    if article.get("status", "published") == "withdrawn":
        return []

    matched_tickers = match_companies(article.get("headline", ""), article.get("body", ""), companies)
    if not matched_tickers:
        return []

    comp_map = {c["ticker"]: c for c in companies}
    matched_companies = [comp_map[t] for t in matched_tickers if t in comp_map]

    body_sentences = split_safe_sentences(article.get("body", ""))
    if not body_sentences:
        return []

    owned = isolate_company_sentences(body_sentences, matched_companies)
    results: list[dict] = []

    for company in matched_companies:
        ticker = company["ticker"]
        comp_sentences = owned.get(ticker) or body_sentences

        total_pos = 0
        total_neg = 0
        best_quote = comp_sentences[0]
        best_rank = (-1, -1)

        for sent in comp_sentences:
            pos, neg = score_sentence(sent)
            total_pos += pos
            total_neg += neg

            rank = (pos + neg, 1 if _sentence_mentions_company(sent, company) else 0)
            if rank > best_rank:
                best_rank = rank
                best_quote = sent

        if total_pos > 0 and total_neg > 0:
            label = "mixed"
        elif total_pos > 0:
            label = "positive"
        elif total_neg > 0:
            label = "negative"
        else:
            label = "neutral"

        results.append(
            {
                "ticker": ticker,
                "article_id": article["id"],
                "sentiment": label,
                "quote": best_quote,
            }
        )

    return results