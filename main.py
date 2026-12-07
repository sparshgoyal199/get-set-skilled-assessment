from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from services.sentiment import extract_article_sentiments
from db import init_db, reset_db, upsert_feed_data, get_all_companies, get_articles_by_ids, get_company_sentiments, replace_article_sentiments
from schemas import IngestRequest, IngestResponse, ResetResponse, SentimentResponse
from services.feed_client import FeedClient


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Market News Assistant", lifespan=lifespan)


@app.post("/reset", response_model=ResetResponse)
def reset_data() -> ResetResponse:
    reset_db()
    return ResetResponse(status="ok")


@app.post("/ingest", response_model=IngestResponse)
async def ingest_feed(payload: IngestRequest) -> IngestResponse:
    client = FeedClient(base_url=payload.feed_url)
    try:
        companies, raw_articles = await client.fetch_all()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Feed ingestion failed: {exc}")

    stored_count, rejected_ids, changed_ids = upsert_feed_data(companies, raw_articles)
    all_companies = get_all_companies()
    for article in get_articles_by_ids(changed_ids):
        sentiment_rows = extract_article_sentiments(article, all_companies)
        replace_article_sentiments(article["id"], sentiment_rows)
    return IngestResponse(stored=stored_count, rejected=rejected_ids)

@app.get("/companies/{ticker}/sentiment", response_model=SentimentResponse)
def company_sentiment(ticker: str) -> SentimentResponse:
    rows = get_company_sentiments(ticker.upper())
    return SentimentResponse(ticker=ticker.upper(), articles=rows)