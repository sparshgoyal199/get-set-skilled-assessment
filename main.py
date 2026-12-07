from fastapi import FastAPI, HTTPException

from schemas import IngestRequest, IngestResponse, ResetResponse
from services.feed_client import FeedClient
from store import store

app = FastAPI(title="Market News Assistant")


@app.post("/reset", response_model=ResetResponse)
def reset_data() -> ResetResponse:
    store.reset()
    return ResetResponse(status="ok")


@app.post("/ingest", response_model=IngestResponse)
async def ingest_feed(payload: IngestRequest) -> IngestResponse:
    client = FeedClient(base_url=payload.feed_url)
    try:
        companies, articles = await client.fetch_all()
        print(companies)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Feed ingestion failed: {exc}")

    stored_count = store.save_feed_data(companies, articles)

    # Validation (rejected IDs) & version/understanding will plug in right here next
    return IngestResponse(stored=stored_count, rejected=[])