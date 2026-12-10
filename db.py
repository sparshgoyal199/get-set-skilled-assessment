import json
import os
import sqlite3
from contextlib import contextmanager
from services.chat_session import SessionState
from typing import Iterator

from services.validator import validate_article

DB_PATH = os.getenv("DB_PATH", "market_news.db")


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS companies (
                ticker TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                aliases_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS articles (
                id TEXT PRIMARY KEY,
                version INTEGER NOT NULL,
                status TEXT NOT NULL,
                headline TEXT NOT NULL,
                body TEXT NOT NULL,
                source TEXT NOT NULL,
                published_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sentiments (
                ticker TEXT NOT NULL,
                article_id TEXT NOT NULL,
                sentiment TEXT NOT NULL,
                quote TEXT NOT NULL,
                PRIMARY KEY (ticker, article_id)
            );
            CREATE TABLE IF NOT EXISTS article_events (
                ticker TEXT NOT NULL,
                article_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                status TEXT NOT NULL,
                value REAL,
                date TEXT NOT NULL,
                published_at TEXT NOT NULL,
                text TEXT NOT NULL,
                PRIMARY KEY (ticker, article_id)
            );

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker TEXT NOT NULL,
                event_type TEXT NOT NULL,
                status TEXT NOT NULL,
                value REAL,
                date TEXT NOT NULL,
                article_ids_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chat_sessions (
                session_id TEXT PRIMARY KEY,
                last_tickers_json TEXT NOT NULL,
                pending_intent TEXT,
                clarify_candidates_json TEXT NOT NULL,
                pending_delete_tickers_json TEXT NOT NULL
            );
            """
        )


def reset_db() -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM sentiments")
        conn.execute("DELETE FROM articles")
        conn.execute("DELETE FROM companies")
        conn.execute("DELETE FROM events")
        conn.execute("DELETE FROM article_events")
        conn.execute("DELETE FROM chat_sessions")


def upsert_feed_data(
    companies: list[dict],
    raw_articles: list[dict],
) -> tuple[int, list[str], list[str]]:
    """
    Validates & upserts companies and articles in a single transaction.
    Returns: (stored_or_updated_count, rejected_ids, changed_article_ids)
    """
    stored_or_updated = 0
    rejected_ids: list[str] = []
    seen_rejected: set[str] = set()
    changed_article_ids: list[str] = []

    with get_conn() as conn:
        # 1. Upsert companies
        for company in companies:
            ticker = company.get("ticker")
            name = company.get("name")
            if not ticker or not name:
                continue
            aliases_json = json.dumps(company.get("aliases", []))
            conn.execute(
                """
                INSERT INTO companies (ticker, name, aliases_json)
                VALUES (?, ?, ?)
                ON CONFLICT(ticker) DO UPDATE SET
                    name = excluded.name,
                    aliases_json = excluded.aliases_json
                """,
                (ticker, name, aliases_json),
            )

        # 2. Validate, deduplicate, and resolve article versions
        for article in raw_articles:
            is_valid, article_id = validate_article(article)
            if not is_valid:
                if article_id and article_id not in seen_rejected:
                    seen_rejected.add(article_id)
                    rejected_ids.append(article_id)
                continue

            version = int(article.get("version", 1))
            status = str(article.get("status", "published"))
            headline = str(article["headline"])
            body = str(article["body"])
            source = str(article.get("source", ""))
            published_at = str(article["published_at"])

            existing = conn.execute(
                "SELECT version FROM articles WHERE id = ?",
                (article_id,),
            ).fetchone()

            if existing is None:
                conn.execute(
                    """
                    INSERT INTO articles (id, version, status, headline, body, source, published_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (article_id, version, status, headline, body, source, published_at),
                )
                stored_or_updated += 1
                changed_article_ids.append(article_id)

            elif version > int(existing["version"]):
                conn.execute(
                    """
                    UPDATE articles
                    SET version = ?, status = ?, headline = ?, body = ?, source = ?, published_at = ?
                    WHERE id = ?
                    """,
                    (version, status, headline, body, source, published_at, article_id),
                )
                stored_or_updated += 1
                changed_article_ids.append(article_id)

            # Else: same or older version -> ignore (handles page overlap & re-ingest)

    return stored_or_updated, rejected_ids, list(dict.fromkeys(changed_article_ids))

def get_all_companies() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT ticker, name, aliases_json FROM companies").fetchall()
    return [
        {"ticker": r["ticker"], "name": r["name"], "aliases": json.loads(r["aliases_json"])}
        for r in rows
    ]


def get_articles_by_ids(article_ids: list[str]) -> list[dict]:
    if not article_ids:
        return []
    placeholders = ",".join("?" for _ in article_ids)
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM articles WHERE id IN ({placeholders})",
            article_ids,
        ).fetchall()
    return [dict(r) for r in rows]


def replace_article_sentiments(article_id: str, sentiment_rows: list[dict]) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM sentiments WHERE article_id = ?", (article_id,))
        for row in sentiment_rows:
            conn.execute(
                """
                INSERT INTO sentiments (ticker, article_id, sentiment, quote)
                VALUES (?, ?, ?, ?)
                """,
                (row["ticker"], row["article_id"], row["sentiment"], row["quote"]),
            )


def get_company_sentiments(ticker: str) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT s.article_id, s.sentiment, s.quote
            FROM sentiments s
            JOIN articles a ON a.id = s.article_id
            WHERE s.ticker = ? AND a.status != 'withdrawn'
            ORDER BY a.published_at ASC, s.article_id ASC
            """,
            (ticker,),
        ).fetchall()
    return [dict(r) for r in rows]

def _normalize_number(value: float | int | None) -> int | float | None:
    if value is None:
        return None
    num = float(value)
    return int(num) if num.is_integer() else num


def replace_article_events(article_id: str, event_rows: list[dict]) -> set[str]:
    """
    Update article_events for one article and return ALL touched tickers
    (both previously linked tickers and newly linked tickers).
    """
    with get_conn() as conn:
        old_rows = conn.execute(
            "SELECT DISTINCT ticker FROM article_events WHERE article_id = ?",
            (article_id,),
        ).fetchall()
        touched_tickers = {r["ticker"] for r in old_rows}

        conn.execute("DELETE FROM article_events WHERE article_id = ?", (article_id,))

        for row in event_rows:
            conn.execute(
                """
                INSERT INTO article_events
                    (ticker, article_id, event_type, status, value, date, published_at, text)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["ticker"],
                    row["article_id"],
                    row["event_type"],
                    row["status"],
                    row["value"],
                    row["date"],
                    row["published_at"],
                    row["text"],
                ),
            )
            touched_tickers.add(row["ticker"])

    return touched_tickers


def get_article_events_for_ticker(ticker: str) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT ae.ticker, ae.article_id, ae.event_type, ae.status,
                   ae.value, ae.date, ae.published_at, ae.text
            FROM article_events ae
            JOIN articles a ON a.id = ae.article_id
            WHERE ae.ticker = ? AND a.status != 'withdrawn'
            """,
            (ticker,),
        ).fetchall()

    results = []
    for r in rows:
        item = dict(r)
        item["value"] = _normalize_number(item["value"])
        results.append(item)
    return results


def replace_company_events(ticker: str, merged_events: list[dict]) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM events WHERE ticker = ?", (ticker,))
        for ev in merged_events:
            conn.execute(
                """
                INSERT INTO events (ticker, event_type, status, value, date, article_ids_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    ticker,
                    ev["event_type"],
                    ev["status"],
                    ev["value"],
                    ev["date"],
                    json.dumps(ev["article_ids"]),
                ),
            )


def get_company_timeline(ticker: str) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT event_type, status, value, date, article_ids_json
            FROM events
            WHERE ticker = ?
            ORDER BY date ASC, id ASC
            """,
            (ticker,),
        ).fetchall()

    return [
        {
            "event_type": r["event_type"],
            "status": r["status"],
            "value": _normalize_number(r["value"]),
            "date": r["date"],
            "article_ids": json.loads(r["article_ids_json"]),
        }
        for r in rows
    ]

def get_chat_session(session_id: str) -> SessionState:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM chat_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    if row is None:
        return SessionState()
    return SessionState(
        last_tickers=json.loads(row["last_tickers_json"]),
        pending_intent=row["pending_intent"],
        clarify_candidates=json.loads(row["clarify_candidates_json"]),
        pending_delete_tickers=json.loads(row["pending_delete_tickers_json"]),
    )


def save_chat_session(session_id: str, state: SessionState) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO chat_sessions (
                session_id, last_tickers_json, pending_intent,
                clarify_candidates_json, pending_delete_tickers_json
            )
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                last_tickers_json = excluded.last_tickers_json,
                pending_intent = excluded.pending_intent,
                clarify_candidates_json = excluded.clarify_candidates_json,
                pending_delete_tickers_json = excluded.pending_delete_tickers_json
            """,
            (
                session_id,
                json.dumps(state.last_tickers),
                state.pending_intent,
                json.dumps(state.clarify_candidates),
                json.dumps(state.pending_delete_tickers),
            ),
        )


def delete_company_data(ticker: str) -> None:
    """
    Remove a company from timeline and sentiment ONLY.
    Never deletes from 'articles' (multi-company safety) or 'companies'.
    """
    with get_conn() as conn:
        conn.execute("DELETE FROM events WHERE ticker = ?", (ticker,))
        conn.execute("DELETE FROM article_events WHERE ticker = ?", (ticker,))
        conn.execute("DELETE FROM sentiments WHERE ticker = ?", (ticker,))