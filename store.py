class MemoryStore:
    def __init__(self) -> None:
        self.companies: dict[str, dict] = {}          # keyed by ticker
        self.articles: dict[tuple[str, int], dict] = {}  # keyed by (id, version)

    def reset(self) -> None:
        self.companies.clear()
        self.articles.clear()

    def save_feed_data(self, companies: list[dict], articles: list[dict]) -> int:
        for company in companies:
            ticker = company.get("ticker")
            if ticker:
                self.companies[ticker] = company

        newly_added = 0
        for article in articles:
            key = (str(article.get("id", "")), int(article.get("version", 1)))
            if key not in self.articles:
                newly_added += 1
            self.articles[key] = article

        return newly_added


store = MemoryStore()