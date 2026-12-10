from collections import Counter


def _dedupe_ids(ids: list[str]) -> list[str]:
    return list(dict.fromkeys(ids))


def _label(ticker: str, company_names: dict[str, str]) -> str:
    name = company_names.get(ticker)
    return f"{name} ({ticker})" if name else ticker


def build_timeline_response(
    ticker: str,
    company_names: dict[str, str],
    events: list[dict],
) -> dict:
    name = _label(ticker, company_names)
    if not events:
        return {
            "intent": "timeline",
            "tickers": [ticker],
            "reply": f"No active events found for {name}.",
            "article_ids": [],
            "needs_confirmation": False,
        }

    lines: list[str] = []
    article_ids: list[str] = []
    for ev in events:
        val_part = f", {ev['value']}" if ev.get("value") is not None else ""
        lines.append(f"- {ev['date']}: {ev['event_type']} ({ev['status']}{val_part})")
        article_ids.extend(ev.get("article_ids", []))

    return {
        "intent": "timeline",
        "tickers": [ticker],
        "reply": f"Timeline for {name}:\n" + "\n".join(lines),
        "article_ids": _dedupe_ids(article_ids),
        "needs_confirmation": False,
    }


def build_sentiment_response(
    ticker: str,
    company_names: dict[str, str],
    sentiments: list[dict],
) -> dict:
    name = _label(ticker, company_names)
    if not sentiments:
        return {
            "intent": "sentiment",
            "tickers": [ticker],
            "reply": f"No active sentiment articles found for {name}.",
            "article_ids": [],
            "needs_confirmation": False,
        }

    counts = Counter(row["sentiment"] for row in sentiments)
    summary = ", ".join(f"{count} {label}" for label, count in counts.items())
    evidence = [f'[{row["sentiment"]}] "{row["quote"]}"' for row in sentiments[:2]]
    article_ids = _dedupe_ids([row["article_id"] for row in sentiments])

    reply = f"Sentiment for {name}: {summary}. Evidence: " + " | ".join(evidence)
    return {
        "intent": "sentiment",
        "tickers": [ticker],
        "reply": reply,
        "article_ids": article_ids,
        "needs_confirmation": False,
    }


def build_compare_response(
    tickers: list[str],
    company_names: dict[str, str],
    events_by_ticker: dict[str, list[dict]],
    sentiments_by_ticker: dict[str, list[dict]],
) -> dict:
    parts: list[str] = []
    all_article_ids: list[str] = []

    for ticker in tickers:
        name = _label(ticker, company_names)
        evs = events_by_ticker.get(ticker, [])
        sents = sentiments_by_ticker.get(ticker, [])

        counts = Counter(row["sentiment"] for row in sents)
        sent_summary = ", ".join(f"{c} {lbl}" for lbl, c in counts.items()) or "no sentiment data"
        ev_summary = ", ".join(f"{e['event_type']} ({e['status']})" for e in evs) or "no events"

        parts.append(f"{name}: {len(evs)} event(s) [{ev_summary}]; sentiment [{sent_summary}].")

        for e in evs:
            all_article_ids.extend(e.get("article_ids", []))
        for s in sents:
            all_article_ids.append(s["article_id"])

    return {
        "intent": "compare",
        "tickers": tickers,
        "reply": " ".join(parts),
        "article_ids": _dedupe_ids(all_article_ids),
        "needs_confirmation": False,
    }


def build_clarify_response(
    candidate_tickers: list[str],
    company_names: dict[str, str],
    reason: str | None = None,
) -> dict:
    if len(candidate_tickers) >= 2:
        options = " or ".join(_label(t, company_names) for t in candidate_tickers)
        reply = f"Did you mean {options}?"
    else:
        reply = reason or "Could you clarify which company and what you would like to know (timeline, sentiment, compare, or delete)?"

    return {
        "intent": "clarify",
        "tickers": candidate_tickers,
        "reply": reply,
        "article_ids": [],
        "needs_confirmation": False,
    }


def build_delete_prompt_response(tickers: list[str], company_names: dict[str, str]) -> dict:
    names = ", ".join(_label(t, company_names) for t in tickers)
    return {
        "intent": "delete",
        "tickers": tickers,
        "reply": f"Are you sure you want to delete timeline and sentiment data for {names}? Reply 'yes' to confirm or 'no' to cancel.",
        "article_ids": [],
        "needs_confirmation": True,
    }


def build_delete_confirmed_response(tickers: list[str], company_names: dict[str, str]) -> dict:
    names = ", ".join(_label(t, company_names) for t in tickers)
    return {
        "intent": "delete",
        "tickers": tickers,
        "reply": f"Deleted timeline and sentiment data for {names}.",
        "article_ids": [],
        "needs_confirmation": False,
    }


def build_cancelled_response(tickers: list[str], company_names: dict[str, str]) -> dict:
    names = ", ".join(_label(t, company_names) for t in tickers)
    return {
        "intent": "cancelled",
        "tickers": tickers,
        "reply": f"Deletion cancelled. Existing data for {names} was kept.",
        "article_ids": [],
        "needs_confirmation": False,
    }


def build_unknown_company_response() -> dict:
    return {
        "intent": "out_of_scope",
        "tickers": [],
        "reply": "That company is not in the current news feed.",
        "article_ids": [],
        "needs_confirmation": False,
    }