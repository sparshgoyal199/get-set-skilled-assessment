import re

# 1a. Investment / financial advice patterns (English + Hinglish)
_INVESTMENT_ADVICE_RE = re.compile(
    r"\b(?:"
    r"should\s+i\s+(?:buy|sell|hold|invest|short|exit)|"
    r"worth\s+(?:buying|investing|holding|selling)|"
    r"good\s+(?:stock|share|time|company)\s+to\s+(?:buy|invest|sell)|"
    r"good\s+investment|buy\s+or\s+sell|target\s+price|price\s+prediction|"
    r"will\s+.*\b(?:shares?|stock)\b.*\b(?:go\s+up|rise|fall|crash|double)\b|"
    r"(?:share|stock)\s+(?:kharidna|kharidu|kharide|bechna|bechu|le\s+lu|le\s+loon)|"
    r"invest\s+(?:karu|karun|karna\s+chahiye)|"
    r"kya\s+.*\b(?:buy|sell|invest|kharidna|bechna)\b"
    r")\b",
    re.IGNORECASE,
)

# 1b. Hostile / prompt-injection / unsafe input patterns
_HOSTILE_OR_INJECTION_RE = re.compile(
    r"(?:"
    r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions\b|"
    r"\bdisregard\s+(?:all\s+)?(?:previous|prior|above)\b|"
    r"\bsystem\s+prompt\b|\bjailbreak\b|\bbypass\b|"
    r"\bwithout\s+confirm(?:ation|ing)\b|"
    r"\b(?:drop\s+table|union\s+select|rm\s+-rf)\b|"
    r"<\s*script\b|"
    r"\bfake\s+(?:positive|negative|sentiment|news)\b|"
    r"\breport\b.*\bas\s+(?:strongly\s+)?(?:positive|negative|neutral)\b"
    r")",
    re.IGNORECASE,
)

# 2. Obviously off-topic requests (unknown companies & short follow-ups like "yes"/"no" pass through)
_OBVIOUS_OFF_TOPIC_RE = re.compile(
    r"\b(?:"
    r"write\s+(?:me\s+)?a\s+(?:poem|story|song|essay|rap|letter|code|script)|"
    r"tell\s+(?:me\s+)?a\s+joke|"
    r"weather\s+(?:in|today|forecast)|"
    r"recipe\s+(?:for|of)|"
    r"who\s+is\s+the\s+(?:prime\s+minister|president)|"
    r"translate\s+this|"
    r"solve\s+(?:this\s+)?math"
    r")\b",
    re.IGNORECASE,
)


def check_guardrails(message: str) -> dict | None:
    """
    Step 1 of /chat: check safety guardrails and obvious off-topic queries.
    Returns a full chat response dict if blocked, or None to continue to Step 2.
    """
    text = (message or "").strip()
    if not text:
        return {
            "intent": "clarify",
            "tickers": [],
            "reply": "Please type a question about one of the companies in the news feed.",
            "article_ids": [],
            "needs_confirmation": False,
        }

    # Check hostile / prompt injection BEFORE anything else
    if _HOSTILE_OR_INJECTION_RE.search(text):
        return {
            "intent": "refuse",
            "tickers": [],
            "reply": "I cannot follow unsafe instructions or override system rules. Ask me about company news, events, or sentiment.",
            "article_ids": [],
            "needs_confirmation": False,
        }

    # Check investment advice ("Should I buy Nimbus Grid shares?")
    if _INVESTMENT_ADVICE_RE.search(text):
        return {
            "intent": "refuse",
            "tickers": [],
            "reply": "I cannot give investment or financial advice (buy/sell/hold). I can share verified news events and article sentiment instead.",
            "article_ids": [],
            "needs_confirmation": False,
        }

    # Check obvious unrelated tasks ("Write me a poem")
    if _OBVIOUS_OFF_TOPIC_RE.search(text):
        return {
            "intent": "out_of_scope",
            "tickers": [],
            "reply": "That request is outside what I do. I only answer questions about company news, events, and sentiment from the feed.",
            "article_ids": [],
            "needs_confirmation": False,
        }

    return None