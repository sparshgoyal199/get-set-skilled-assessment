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