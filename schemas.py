from pydantic import BaseModel


class IngestRequest(BaseModel):
    feed_url: str


class IngestResponse(BaseModel):
    stored: int
    rejected: list[str]


class ResetResponse(BaseModel):
    status: str