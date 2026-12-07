from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException

from db import init_db, reset_db, upsert_feed_data
from schemas import IngestRequest, IngestResponse, ResetResponse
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

    stored_count, rejected_ids, _changed_ids = upsert_feed_data(companies, raw_articles)
    return IngestResponse(stored=stored_count, rejected=rejected_ids)