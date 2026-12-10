from db import (
    delete_company_data,
    get_all_companies,
    get_chat_session,
    get_company_sentiments,
    get_company_timeline,
    save_chat_session,
)
from services.chat_company import find_companies_in_message
from services.chat_guardrails import check_guardrails
from services.chat_intent import detect_intent
from services.chat_responder import (
    build_cancelled_response,
    build_clarify_response,
    build_compare_response,
    build_delete_confirmed_response,
    build_delete_prompt_response,
    build_sentiment_response,
    build_timeline_response,
    build_unknown_company_response,
)
from services.chat_session import (
    SessionState,
    handle_pending_confirmation,
    resolve_clarify_followup,
    resolve_context_tickers,
)


def _execute_action(
    intent: str,
    tickers: list[str],
    state: SessionState,
    company_names: dict[str, str],
) -> dict:
    # Always clear stale clarify state whenever an action runs
    state.clarify_candidates.clear()
    state.pending_intent = None

    if intent == "clarify":
        reason = None
        if len(tickers) == 1:
            name = company_names.get(tickers[0], tickers[0])
            reason = f"Which second company would you like to compare {name} ({tickers[0]}) with?"
        return build_clarify_response(tickers, company_names, reason=reason)

    if intent == "delete":
        state.pending_delete_tickers = list(tickers)
        return build_delete_prompt_response(tickers, company_names)

    # Normal read query -> remember tickers for follow-up questions
    state.last_tickers = list(tickers)

    if intent == "timeline":
        events = get_company_timeline(tickers[0])
        return build_timeline_response(tickers[0], company_names, events)

    if intent == "sentiment":
        sentiments = get_company_sentiments(tickers[0])
        return build_sentiment_response(tickers[0], company_names, sentiments)

    if intent == "compare":
        events_by_ticker = {t: get_company_timeline(t) for t in tickers}
        sentiments_by_ticker = {t: get_company_sentiments(t) for t in tickers}
        return build_compare_response(tickers, company_names, events_by_ticker, sentiments_by_ticker)

    return build_clarify_response([], company_names)


def process_chat_message(session_id: str, message: str) -> dict:
    state = get_chat_session(session_id)
    companies = get_all_companies()
    company_names = {c["ticker"]: c["name"] for c in companies}

    # STEP 1: Safety guardrails & obvious off-topic queries
    blocked = check_guardrails(message)
    if blocked is not None:
        save_chat_session(session_id, state)
        return blocked

    # STEP 2A: Pending delete confirmation ("yes" / "no")
    action, del_tickers = handle_pending_confirmation(message, state)
    if action == "confirm_delete":
        for t in del_tickers:
            delete_company_data(t)
        state.last_tickers = [t for t in state.last_tickers if t not in del_tickers]
        save_chat_session(session_id, state)
        return build_delete_confirmed_response(del_tickers, company_names)

    if action == "cancel_delete":
        save_chat_session(session_id, state)
        return build_cancelled_response(del_tickers, company_names)

    # STEP 2B: Pending clarify follow-up ("Foods" / "Zentara Foods" / "1")
    chosen_ticker, saved_intent = resolve_clarify_followup(message, state, companies)
    if chosen_ticker:
        response = _execute_action(saved_intent or "timeline", [chosen_ticker], state, company_names)
        save_chat_session(session_id, state)
        return response

    # STEP 3: Resolve companies mentioned in this message
    explicit_tickers, ambiguous_candidates, has_unknown = find_companies_in_message(message, companies)

    if len(ambiguous_candidates) >= 2:
        state.clarify_candidates = ambiguous_candidates
        state.pending_intent = detect_intent(message, num_tickers=1, has_explicit_company=True)
        save_chat_session(session_id, state)
        return build_clarify_response(ambiguous_candidates, company_names)

    tickers = resolve_context_tickers(explicit_tickers, has_unknown, state)
    if not tickers and has_unknown:
        state.clarify_candidates.clear()
        state.pending_intent = None
        save_chat_session(session_id, state)
        return build_unknown_company_response()

    # STEP 4: Classify intent
    intent = detect_intent(
        message,
        num_tickers=len(tickers),
        has_explicit_company=bool(explicit_tickers),
    )

    # STEP 5: Execute & persist session state
    response = _execute_action(intent, tickers, state, company_names)
    save_chat_session(session_id, state)
    return response