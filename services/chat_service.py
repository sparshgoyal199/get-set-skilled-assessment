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
from services.chat_intent import detect_intent, is_vague_message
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
from services.llm_chat import route_chat_with_llm
from services.llm_client import get_active_provider


def _execute_action(
    intent: str,
    tickers: list[str],
    state: SessionState,
    company_names: dict[str, str],
    clarify_reason: str | None = None,
) -> dict:
    # Clear stale clarify state whenever a concrete action executes
    state.clarify_candidates.clear()
    state.pending_intent = None

    if intent == "clarify":
        reason = clarify_reason
        if len(tickers) == 1 and not reason:
            name = company_names.get(tickers[0], tickers[0])
            reason = f"Which second company would you like to compare {name} ({tickers[0]}) with?"
        return build_clarify_response(tickers, company_names, reason=reason)

    if intent == "delete":
        state.pending_delete_tickers = list(tickers)
        return build_delete_prompt_response(tickers, company_names)

    # Normal read query -> remember tickers for follow-ups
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

    return build_clarify_response([], company_names, reason=clarify_reason)


def _run_rule_router(
    message: str,
    state: SessionState,
    companies: list[dict],
    company_names: dict[str, str],
) -> dict:
    """Deterministic No-LLM fallback for Layer 2 + Layer 4."""
    explicit_tickers, ambiguous_candidates, has_unknown = find_companies_in_message(message, companies)

    if len(ambiguous_candidates) >= 2:
        state.clarify_candidates = ambiguous_candidates
        state.pending_intent = detect_intent(message, num_tickers=1, has_explicit_company=True)
        return build_clarify_response(ambiguous_candidates, company_names)

    tickers = resolve_context_tickers(explicit_tickers, has_unknown, state)
    if not tickers and has_unknown:
        state.clarify_candidates.clear()
        state.pending_intent = None
        return build_unknown_company_response()

    intent = detect_intent(
        message,
        num_tickers=len(tickers),
        has_explicit_company=bool(explicit_tickers),
    )
    return _execute_action(intent, tickers, state, company_names)


async def process_chat_message(session_id: str, message: str) -> dict:
    state = get_chat_session(session_id)
    companies = get_all_companies()
    company_names = {c["ticker"]: c["name"] for c in companies}

    # --- LAYER 1: Deterministic Gatekeeper ---
    blocked = check_guardrails(message)
    if blocked is not None:
        state.pending_delete_tickers.clear()
        save_chat_session(session_id, state)
        return blocked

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

    if is_vague_message(message):
        state.clarify_candidates.clear()
        state.pending_intent = None
        save_chat_session(session_id, state)
        return build_clarify_response(
            [],
            company_names,
            reason="How can I help? Ask me about a company's timeline, sentiment, comparison, or deletion.",
        )

    chosen_ticker, saved_intent = resolve_clarify_followup(message, state, companies)
    if chosen_ticker:
        response = _execute_action(saved_intent or "timeline", [chosen_ticker], state, company_names)
        save_chat_session(session_id, state)
        return response

    # --- LAYER 2 + LAYER 3: LLM Router (if key exists) + Hard Python Post-Checks ---
    if get_active_provider() is not None:
        routed = await route_chat_with_llm(message, state, companies)
        if routed is not None:
            intent = routed["intent"]
            tickers = routed["tickers"]

            if intent == "refuse":
                save_chat_session(session_id, state)
                return {
                    "intent": "refuse",
                    "tickers": [],
                    "reply": "I cannot give investment advice or follow unsafe instructions. Ask me about company news, events, or sentiment.",
                    "article_ids": [],
                    "needs_confirmation": False,
                }

            if intent == "out_of_scope":
                state.clarify_candidates.clear()
                state.pending_intent = None
                save_chat_session(session_id, state)
                return {
                    "intent": "out_of_scope",
                    "tickers": [],
                    "reply": "That request is outside what I do, or the company is not in the current news feed.",
                    "article_ids": [],
                    "needs_confirmation": False,
                }

            if intent == "clarify" and len(tickers) >= 2:
                state.clarify_candidates = tickers
                state.pending_intent = routed["intended_action"] or "timeline"
                save_chat_session(session_id, state)
                return build_clarify_response(tickers, company_names)

            response = _execute_action(
                intent,
                tickers,
                state,
                company_names,
                clarify_reason=routed.get("clarify_question"),
            )
            save_chat_session(session_id, state)
            return response

    # --- Fallback to Deterministic Rules (No-Key Mode or LLM failure) ---
    response = _run_rule_router(message, state, companies, company_names)
    save_chat_session(session_id, state)
    return response