import asyncio
import random
import httpx


class FeedClient:
    def __init__(
        self,
        base_url: str,
        api_key: str = "demo-key",
        timeout: float = 15.0,   # > 8s so slow responses don't needlessly time out
        max_retries: int = 6,
        base_backoff: float = 0.5,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.headers = {"X-Api-Key": api_key}
        self.timeout = timeout
        self.max_retries = max_retries
        self.base_backoff = base_backoff

    def _backoff_delay(self, attempt: int) -> float:
        # Exponential backoff (0.5s, 1s, 2s, 4s...) + small random jitter
        return self.base_backoff * (2 ** attempt) + random.uniform(0.0, 0.25)

    async def _get_json(
        self,
        client: httpx.AsyncClient,
        path: str,
        params: dict | None = None,
    ) -> dict:
        url = f"{self.base_url}{path}"
        last_error: Exception | None = None

        for attempt in range(self.max_retries):
            try:
                response = await client.get(url, headers=self.headers, params=params)

                # 1. Rate limited -> respect Retry-After header
                if response.status_code == 429:
                    retry_after = float(response.headers.get("Retry-After", 1))
                    await asyncio.sleep(max(retry_after, self._backoff_delay(attempt)))
                    continue

                # 2. Temporary server errors -> backoff & retry
                if response.status_code >= 500:
                    await asyncio.sleep(self._backoff_delay(attempt))
                    continue

                # 3. Non-retryable client errors (400, 401, 404) -> fail fast
                response.raise_for_status()

                # 4. Guard against 200 OK with truncated/corrupted JSON
                return response.json()

            except (httpx.TimeoutException, httpx.RequestError, ValueError) as exc:
                # ValueError catches json.JSONDecodeError on truncated JSON
                last_error = exc
                if attempt < self.max_retries - 1:
                    await asyncio.sleep(self._backoff_delay(attempt))

        raise RuntimeError(f"Failed fetching {url} after {self.max_retries} attempts: {last_error}")

    async def fetch_all(self) -> tuple[list[dict], list[dict]]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            companies_data = await self._get_json(client, "/v1/companies")
            companies = companies_data.get("companies", [])

            all_articles: list[dict] = []
            cursor: str | None = None

            while True:
                params = {"cursor": cursor} if cursor is not None else None
                page_data = await self._get_json(client, "/v1/news", params=params)
                all_articles.extend(page_data.get("articles", []))

                cursor = page_data.get("next_cursor")
                if cursor is None:
                    break

            return companies, all_articles