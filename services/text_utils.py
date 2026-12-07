import html
import re

_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_BLOCK_TAG_RE = re.compile(r"</?(?:p|div|tr|table|li|h[1-6]|br)\b[^>]*>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MULTI_SPACE_RE = re.compile(r"\s+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def clean_html_text(raw_text: str) -> str:
    """Strip HTML tags, decode HTML entities, and normalize whitespace."""
    if not raw_text:
        return ""
    text = _SCRIPT_STYLE_RE.sub(" ", raw_text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = html.unescape(text)
    return _MULTI_SPACE_RE.sub(" ", text).strip()


def clean_html_sentences(raw_text: str) -> list[str]:
    """Split HTML body into clean verbatim sentences without merging table cells or paragraphs."""
    if not raw_text:
        return []
    text = _SCRIPT_STYLE_RE.sub("\n", raw_text)
    text = _BLOCK_TAG_RE.sub("\n", text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = html.unescape(text)
    return [
        _MULTI_SPACE_RE.sub(" ", chunk).strip()
        for chunk in _SENTENCE_SPLIT_RE.split(text)
        if chunk.strip()
    ]