from datetime import datetime


def _is_non_empty_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_valid_iso8601(value: object) -> bool:
    if not _is_non_empty_str(value):
        return False
    try:
        # datetime.fromisoformat parses ISO 8601 strings (including timezone offsets & 'Z' in Py 3.11+)
        # Reject date-only strings if time isn't present? Optional, but standard ISO dates parse cleanly,
        # while "05/11/2026" raises ValueError.
        datetime.fromisoformat(value.strip())
        return True
    except ValueError:
        return False


def validate_article(article: dict) -> tuple[bool, str | None]:
    """
    Returns (is_valid, article_id).
    Rejects records lacking id, headline, or body (or empty), or invalid ISO 8601 published_at.
    """
    raw_id = article.get("id")
    article_id = raw_id.strip() if isinstance(raw_id, str) and raw_id.strip() else None

    if article_id is None:
        return False, None

    if not _is_non_empty_str(article.get("headline")):
        return False, article_id

    if not _is_non_empty_str(article.get("body")):
        return False, article_id

    if not _is_valid_iso8601(article.get("published_at")):
        return False, article_id

    return True, article_id