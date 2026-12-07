import json
import os
import sqlite3
from contextlib import contextmanager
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
            """
        )


def reset_db() -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM sentiments")
        conn.execute("DELETE FROM articles")
        conn.execute("DELETE FROM companies")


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