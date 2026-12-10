from dataclasses import dataclass, field
import re


@dataclass
class SessionState:
    last_tickers: list[str] = field(default_factory=list)
    pending_intent: str | None = None
    clarify_candidates: list[str] = field(default_factory=list)
    pending_delete_tickers: list[str] = field(default_factory=list)


# Word boundaries ensure "no" doesn't match "now", and "yes" doesn't match "yesterday"
_YES_RE = re.compile(
    r"^\s*(?:yes|y|yeah|yep|yup|sure|confirm|ok|okay|haan|ha|kar\s+do|proceed|delete\s+it)(?:\s+please)?\s*[.!]?\s*$",
    re.IGNORECASE,
)
_NO_RE = re.compile(
    r"^\s*(?:no|n|nope|nah|cancel|stop|abort|nahi|mat\s+karo|rehne\s+do|don'?t|do\s+not)(?:\s+thanks?)?\s*[.!]?\s*$",
    re.IGNORECASE,
)


def handle_pending_confirmation(message: str, state: SessionState) -> tuple[str | None, list[str]]:
    """
    Step 2A: If waiting on a delete confirmation, check user's reply.
    Returns:
      - ("confirm_delete", tickers) -> user confirmed
      - ("cancel_delete", tickers)  -> user declined
      - (None, [])                  -> user switched topic; pending delete is cleared
    """
    if not state.pending_delete_tickers:
        return None, []

    tickers = list(state.pending_delete_tickers)
    state.pending_delete_tickers.clear()  # Always clear pending state once handled or skipped

    if _NO_RE.match(message):
        return "cancel_delete", tickers

    if _YES_RE.match(message):
        return "confirm_delete", tickers

    # User ignored confirmation and asked something else -> let new query run
    return None, []


def resolve_clarify_followup(
    message: str,
    state: SessionState,
    companies: list[dict],
) -> tuple[str | None, str | None]:
    """
    Step 2B: If waiting on a 'clarify' choice (e.g. ZENF vs ZENC), try resolving
    the user's reply against state.clarify_candidates.
    Returns (resolved_ticker, saved_intent) or (None, None) if not resolved.
    """
    if not state.clarify_candidates:
        return None, None

    comp_map = {c["ticker"]: c for c in companies}
    candidates = [comp_map[t] for t in state.clarify_candidates if t in comp_map]
    if not candidates:
        state.clarify_candidates.clear()
        state.pending_intent = None
        return None, None

    text = message.strip()
    lower = text.lower()

    # 1. Check positional replies ("1" / "first", "2" / "second")
    if lower in {"1", "first", "first one"} and len(candidates) >= 1:
        matched = [candidates[0]["ticker"]]
    elif lower in {"2", "second", "second one"} and len(candidates) >= 2:
        matched = [candidates[1]["ticker"]]
    else:
        # 2. Match exact ticker, full name, or distinguishing word (e.g., "Foods" vs "Finance")
        name_token_sets = {
            c["ticker"]: set(re.findall(r"[a-z0-9]+", c["name"].lower()))
            for c in candidates
        }
        # Words shared by ALL candidates (like "zentara") cannot disambiguate
        shared_tokens = set.intersection(*name_token_sets.values()) if len(name_token_sets) > 1 else set()

        matched = []
        for c in candidates:
            ticker = c["ticker"]
            distinct_words = name_token_sets[ticker] - shared_tokens
            if (
                re.search(rf"\b{re.escape(ticker)}\b", text, re.IGNORECASE)
                or re.search(rf"\b{re.escape(c['name'])}\b", text, re.IGNORECASE)
                or any(re.search(rf"\b{re.escape(w)}\b", lower) for w in distinct_words)
            ):
                matched.append(ticker)

    if len(matched) == 1:
        saved_intent = state.pending_intent
        state.clarify_candidates.clear()
        state.pending_intent = None
        return matched[0], saved_intent

    # Didn't resolve cleanly -> clear old clarify if user is asking a brand-new multi-word question
    if len(text.split()) >= 4:
        state.clarify_candidates.clear()
        state.pending_intent = None

    return None, None


def resolve_context_tickers(
    explicit_tickers: list[str],
    has_unknown_company: bool,
    state: SessionState,
) -> list[str]:
    """
    Step 2C: Inherit last_tickers ONLY when the user didn't name any company
    (e.g., "and is it good or bad?"). Never inherit if they asked about an unknown company ("Tesla").
    """
    if explicit_tickers:
        return explicit_tickers
    if has_unknown_company:
        return []
    return list(state.last_tickers)