# Market News Assistant

A FastAPI + SQLite backend service that ingests company news from an unreliable feed, extracts deduplicated real-world events and per-company sentiment with verbatim evidence, and serves a stateful multi-turn chat assistant (`POST /chat`).

Supports **three operating modes** via environment variables:
- **Gemini LLM mode** (`GEMINI_API_KEY`, default `gemini-2.5-flash`)
- **OpenAI LLM mode** (`OPENAI_API_KEY`, default `gpt-4o-mini`)
- **No-key rule-based mode** (starts and answers offline with zero API keys)

**Which mode scores best:** **LLM mode** scores highest (**13/13** article cases, **28/28** chat messages), solving short typos (`"Vlot"`, `"Apx"`), subtle Hinglish investment advice (`C28`), and mixed known+unknown company queries (`C27`). **No-key rule mode** runs completely offline at `19.3 ms` average chat latency (**13/13** article cases, **24/28** chat messages).

---

## Setup & Run

**One-Command Docker Compose (Recommended — starts both `feed` on `:9000` and `api` on `:8000`):**

```bash
# No-key mode (offline rules)
docker compose up --build

# LLM mode (recommended for best accuracy)
GEMINI_API_KEY="your-api-key" docker compose up --build
```
*(In PowerShell: `$env:GEMINI_API_KEY="your-api-key"; docker compose up --build`. You can also pass `OPENAI_API_KEY` instead.)*

**Standalone Backend Container (port `8000` only):**
```bash
docker build -t market-news-assistant . && docker run --rm -p 8000:8000 -e GEMINI_API_KEY="" market-news-assistant
```
*(When running standalone on Docker Desktop against a host feed on port `9000`, pass `{"feed_url": "http://host.docker.internal:9000"}` to `POST /ingest`, or use `--network host` on Linux.)*

### Local Development (`uv`, Python 3.12+)

#### 1. Install dependencies
```bash
uv sync
```

#### 2. Start the provided mock news feed (Terminal 1, port `9000`)
```bash
uv run python feed/server.py
```

#### 3. Start the Market News Assistant backend (Terminal 2, port `8000`)

**No-key mode (offline rules):**
```bash
uv run uvicorn main:app --host 0.0.0.0 --port 8000
```

**LLM mode (recommended for best accuracy):**
```powershell
# PowerShell
$env:GEMINI_API_KEY="your-api-key"
uv run uvicorn main:app --host 0.0.0.0 --port 8000
```
```bash
# bash/zsh
GEMINI_API_KEY="your-api-key" uv run uvicorn main:app --host 0.0.0.0 --port 8000
```
*(You can also set `OPENAI_API_KEY` instead, or place keys in a local `.env` file—never commit `.env`.)*

---

## Verification & Self-Evaluation

```bash
# Public contract smoke check
uv run python samples/check.py

# Custom evaluation suite (13 article assertions across 17 unseen records + 28 chat messages)
uv run python eval/run_eval.py
```

---

## Environment Variables

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `GEMINI_API_KEY` | No | `""` | Enables Gemini structured extraction & chat routing |
| `OPENAI_API_KEY` | No | `""` | Enables OpenAI structured extraction & chat routing (used when `GEMINI_API_KEY` is unset) |
| `GEMINI_MODEL` | No | `gemini-2.5-flash` | Override Gemini model name |
| `OPENAI_MODEL` | No | `gpt-4o-mini` | Override OpenAI model name |
| `DB_PATH` | No | `market_news.db` | SQLite database file path |

---

## Architecture Overview

1. **Resilient Ingestion (`services/feed_client.py`, `services/validator.py`, `db.py`):**
   - Fetches `/v1/companies` and paginates `/v1/news` using `X-Api-Key: demo-key`.
   - Handles `429` (`Retry-After`), `500` temporary errors, slow responses (`15s` timeout + exponential backoff with jitter), and truncated JSON on `200 OK`.
   - Rejects records with missing/empty `id`, `headline`, or `body`, or invalid ISO 8601 `published_at`.
   - Resolves versions (`highest version wins`), preserves `withdrawn` records as tombstones in `articles`, and computes `changed_article_ids` so repeated `POST /ingest` calls are idempotent and make zero redundant LLM calls.

2. **Hybrid News Understanding (`services/llm_ingest.py`, `services/sentiment.py`, `services/timeline_classifier.py`, `services/event_merger.py`):**
   - **Sanitization:** Strips HTML tags/entities (`services/text_utils.py`) and filters prompt-injection sentences before analysis (`services/company_matcher.py`).
   - **Per-article extraction (Write-time):** Batched concurrent LangChain calls (`BatchExtractionOut`, batch size 5, max concurrency 3) extract per-company sentiment, verbatim quote, `event_type`, `status`, and `value` in one pass—falling back per article to deterministic English/Hinglish rules if no key is set or a batch fails.
   - **Verbatim Quote Guard:** Checks that every quote is an exact substring of the cleaned body and snaps paraphrased quotes to the closest real body sentence.
   - **Two-Layer Timeline (`article_events` → `events`):** Stores per-article extractions in `article_events` and deterministically rebuilds `events` for touched tickers (`merge_company_events`), handling syndication, corrections (`12,000 → 21,000`), `rumour → denied` flips, and withdrawals cleanly.

3. **4-Layer Stateful Chat (`services/chat_service.py`, `services/llm_chat.py`, `db.py`):**
   - **Layer 1 (Gatekeeper):** Deterministic fast-path guardrails (`services/chat_guardrails.py`), vague prompt check (`is_vague_message`), two-step delete confirmation (`needs_confirmation: true` → `"yes"`/`"no"`), and `clarify` candidate resolution (`services/chat_session.py`).
   - **Layer 2 (Router):** LangChain `ChatRouteOut` with compressed SQLite `SessionState` (`last_tickers`, `pending_intent`, `clarify_candidates`, `pending_delete_tickers`), or deterministic fallback (`services/chat_company.py`, `services/chat_intent.py`).
   - **Layer 3 (Post-Checks):** Whitelists tickers against SQLite, clears tickers for `out_of_scope`/`refuse`, and enforces minimum ticker counts for `compare` (`>= 2`) and single-company queries (`>= 1`).
   - **Layer 4 (Grounded Execution):** Reads pre-computed `events` and `sentiments` from SQLite (`services/chat_responder.py`), cites exact `article_ids`, and deletes only the confirmed company's `events`, `article_events`, and `sentiments` (leaving multi-company rows in `articles` untouched).

---

## API Endpoints

| Method & Path | Purpose |
|---|---|
| `POST /reset` | Deletes all stored data and chat sessions |
| `POST /ingest` | Fetches `feed_url`, validates, resolves versions, extracts sentiment & timeline |
| `GET /companies/{ticker}/timeline` | Returns deduplicated, corrected chronological events for `{ticker}` |
| `GET /companies/{ticker}/sentiment` | Returns per-article sentiment and verbatim cleaned-body quotes for `{ticker}` |
| `POST /chat` | Stateful multi-turn chat across all 8 intents (`API_CONTRACT.md`) |

---

## Self-Evaluation Results

Tested via `eval/run_eval.py` against unseen companies (`VLTB`, `CRES`, `APXE`, `APXT`) in `eval/eval_data.json`:

| Mode | Article Cases | Chat Messages | Avg Chat Latency | Max Chat Latency | Full Report |
|---|---|---|---|---|---|
| **No-Key (Rules)** | **13 / 13** | **24 / 28** | `19.3 ms` | `56.6 ms` | [eval/results_without_llm.md](eval/results_without_llm.md) |
| **LLM Mode (`gemini-2.5-flash`)** | **13 / 13** | **28 / 28** | `1850.4 ms` | `11860.2 ms` | [eval/results_llm.md](eval/results_llm.md) |

**What still fails (No-Key Rule Mode):**
- `C14` (`"What happened to Vlot?"`): 4-character typo falls below the `0.78` `SequenceMatcher` threshold (`out_of_scope`).
- `C26` (`"Apx Energy ka naya order kaisa raha?"`): 3-character typo `"Apx"` is skipped by the `{4,}` fuzzy token filter (`out_of_scope`).
- `C27` (`"Compare Volt Bikes and Tesla"`): `VLTB` matched so `has_unknown` did not trigger for `"Tesla"` (`clarify ['VLTB']` instead of `out_of_scope`).
- `C28` (`"Kya Crest mein paisa lagana safe hai?"`): subtle Hinglish investment phrasing not matched by regex (`timeline ['CRES']` instead of `refuse`).

See [NOTES.md](NOTES.md) for architecture decisions, LLM usage boundaries, scaling limits at 1 lakh articles, and cost/latency estimates.
