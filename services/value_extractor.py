import re

# 1. Strip non-event numbers first
_QUARTER_RE = re.compile(r"\bQ[1-4]\b", re.IGNORECASE)
_PERCENT_RE = re.compile(r"\b\d[\d,]*(?:\.\d+)?\s*(?:%|\bpercent\b|\bper\s+cent\b)", re.IGNORECASE)
_ORDINAL_RE = re.compile(r"\b\d+(?:st|nd|rd|th)\b", re.IGNORECASE)
_YEAR_RE = re.compile(
    r"\b(?:19|20)\d{2}\b(?!\s*(?:crores?|lakhs?|units?|scooters?|cars?|vehicles?|bikes?|employees?|people|staff|workers?|jobs?)\b)",
    re.IGNORECASE,
)

# 2. Strip superseded / negated numbers in corrections ("not 12,000", "from 12,000 to 21,000")
_NEGATED_NUM_RE = re.compile(
    r"\b(?:not|instead\s+of|down\s+from|up\s+from|earlier|previously|vs\.?|versus)\s+"
    r"\d[\d,]*(?:\.\d+)?(?:\s*(?:crores?|lakhs?|units?|scooters?|cars?|vehicles?|bikes?|employees?|people|staff|workers?|jobs?))?\b",
    re.IGNORECASE,
)
_RANGE_OLD_NUM_RE = re.compile(r"\bfrom\s+\d[\d,]*(?:\.\d+)?\s+to\s+(?=\d)", re.IGNORECASE)

# 3. Unit-anchored event numbers (Pass 1)
_UNIT_WORDS = (
    r"crores?|lakhs?|units?|scooters?|cars?|vehicles?|bikes?|devices?|products?|"
    r"employees?|people|staff|workers?|jobs?"
)
_NUMBER_WITH_UNIT_RE = re.compile(
    rf"\b(\d[\d,]*(?:\.\d+)?)\s+(?:{_UNIT_WORDS})\b",
    re.IGNORECASE,
)

# 4. Unit header hint & bare number fallback for HTML tables like n012: "Revenue (crore) Q3 482"
_UNIT_HINT_RE = re.compile(rf"\b(?:{_UNIT_WORDS})\b", re.IGNORECASE)
_STANDALONE_NUM_RE = re.compile(r"\b(\d[\d,]*(?:\.\d+)?)\b")


def _parse_number(raw: str) -> int | float:
    cleaned = raw.replace(",", "")
    value = float(cleaned)
    return int(value) if value.is_integer() else value


def extract_event_value(text: str) -> int | float | None:
    """
    Extract the event's main numeric value (units, crore, or people), or None.
    Ignores quarters (Q3), percentages (18%), years (2026), and negated correction numbers.
    """
    if not text:
        return None

    cleaned = _QUARTER_RE.sub(" ", text)
    cleaned = _PERCENT_RE.sub(" ", cleaned)
    cleaned = _ORDINAL_RE.sub(" ", cleaned)
    cleaned = _YEAR_RE.sub(" ", cleaned)
    cleaned = _RANGE_OLD_NUM_RE.sub(" ", cleaned)
    cleaned = _NEGATED_NUM_RE.sub(" ", cleaned)

    # Pass 1: Explicit "<number> <unit>" (e.g. "21,000 units", "165 crore", "400 employees")
    unit_match = _NUMBER_WITH_UNIT_RE.search(cleaned)
    if unit_match:
        return _parse_number(unit_match.group(1))

    # Pass 2: Table / header fallback (e.g. "Revenue (crore) ... 482")
    if _UNIT_HINT_RE.search(cleaned):
        bare_match = _STANDALONE_NUM_RE.search(cleaned)
        if bare_match:
            return _parse_number(bare_match.group(1))

    return None