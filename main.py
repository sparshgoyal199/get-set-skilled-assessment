from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from services.sentiment import extract_article_sentiments
from db import init_db, reset_db, upsert_feed_data, get_all_companies, get_articles_by_ids, get_company_sentiments, replace_article_sentiments, get_article_events_for_ticker, get_company_timeline, replace_article_events, replace_company_events
from schemas import IngestRequest, IngestResponse, ResetResponse, SentimentResponse, TimelineResponse, ChatRequest, ChatResponse
from services.feed_client import FeedClient
from services.timeline_classifier import extract_article_events
from services.event_merger import merge_company_events
from services.chat_service import process_chat_message
from services.llm_ingest import extract_articles_hybrid


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Market News Assistant", lifespan=lifespan)


@app.post("/reset", response_model=ResetResponse)
def reset_data() -> ResetResponse:
    reset_db()
    return ResetResponse(status="ok")


# @app.post("/ingest", response_model=IngestResponse)
# async def ingest_feed(payload: IngestRequest) -> IngestResponse:
#     client = FeedClient(base_url=payload.feed_url)
#     try:
#         companies, raw_articles = await client.fetch_all()
#     except Exception as exc:
#         raise HTTPException(status_code=502, detail=f"Feed ingestion failed: {exc}")

#     stored_count, rejected_ids, changed_ids = upsert_feed_data(companies, raw_articles)
#     all_companies = get_all_companies()
#     touched_tickers: set[str] = set()

#     for article in get_articles_by_ids(changed_ids):
#         sentiment_rows = extract_article_sentiments(article, all_companies)
#         replace_article_sentiments(article["id"], sentiment_rows)
#         article_event_rows = extract_article_events(article, all_companies)
#         touched_tickers.update(replace_article_events(article["id"], article_event_rows))

#     for ticker in touched_tickers:
#         raw_ticker_events = get_article_events_for_ticker(ticker) # containing new, old and updated(deleted withdrawn) article events.
#         merged_by_ticker = merge_company_events(raw_ticker_events, all_companies)
#         replace_company_events(ticker, merged_by_ticker.get(ticker, []))
#     return IngestResponse(stored=stored_count, rejected=rejected_ids)

@app.post("/ingest", response_model=IngestResponse)
async def ingest_feed(payload: IngestRequest) -> IngestResponse:
    client = FeedClient(base_url=payload.feed_url)
    try:
        companies, raw_articles = await client.fetch_all()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Feed ingestion failed: {exc}")

    stored_count, rejected_ids, changed_ids = upsert_feed_data(companies, raw_articles)
    all_companies = get_all_companies()
    changed_articles = get_articles_by_ids(changed_ids)
    extracted_by_id = await extract_articles_hybrid(changed_articles, all_companies)
    
    touched_tickers: set[str] = set()
    for article in changed_articles:
        sentiment_rows, article_event_rows = extracted_by_id.get(article["id"], ([], []))
        replace_article_sentiments(article["id"], sentiment_rows)
        touched_tickers.update(replace_article_events(article["id"], article_event_rows))
    
    for ticker in touched_tickers:
        raw_ticker_events = get_article_events_for_ticker(ticker)
        merged_by_ticker = merge_company_events(raw_ticker_events, all_companies)
        replace_company_events(ticker, merged_by_ticker.get(ticker, []))
    return IngestResponse(stored=stored_count, rejected=rejected_ids)

@app.get("/companies/{ticker}/sentiment", response_model=SentimentResponse)
def company_sentiment(ticker: str) -> SentimentResponse:
    rows = get_company_sentiments(ticker.upper())
    return SentimentResponse(ticker=ticker.upper(), articles=rows)

@app.get("/companies/{ticker}/timeline", response_model=TimelineResponse)
def company_timeline(ticker: str) -> TimelineResponse:
    events = get_company_timeline(ticker.upper())
    return TimelineResponse(ticker=ticker.upper(), events=events)

@app.post("/chat", response_model=ChatResponse)
async def chat_endpoint(payload: ChatRequest) -> ChatResponse:
    result = await process_chat_message(payload.session_id, payload.message)
    return ChatResponse(**result)