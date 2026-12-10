from pydantic import BaseModel


class IngestRequest(BaseModel):
    feed_url: str


class IngestResponse(BaseModel):
    stored: int
    rejected: list[str]


class ResetResponse(BaseModel):
    status: str

class SentimentArticleOut(BaseModel):
    article_id: str
    sentiment: str
    quote: str


class SentimentResponse(BaseModel):
    ticker: str
    articles: list[SentimentArticleOut]

class TimelineEventOut(BaseModel):
    event_type: str
    status: str
    value: int | float | None = None
    date: str
    article_ids: list[str]


class TimelineResponse(BaseModel):
    ticker: str
    events: list[TimelineEventOut]

class ChatRequest(BaseModel):
    session_id: str
    message: str


class ChatResponse(BaseModel):
    intent: str
    tickers: list[str]
    reply: str
    article_ids: list[str]
    needs_confirmation: bool