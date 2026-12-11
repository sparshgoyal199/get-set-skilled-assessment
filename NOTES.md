# Engineering Notes

## 1. Three Design Decisions & What Was Rejected

### Decision 1: Two-Layer SQLite Timeline (`article_events` + `events`) + `withdrawn` Tombstones
- **What we chose:** Keep `articles` as the latest-version store (preserving `status = "withdrawn"` rows as tombstones), store per-`(ticker, article_id)` extractions in `article_events`, and rebuild the merged `events` table only for touched tickers via `merge_company_events()`.
- **What was rejected:** (a) Deleting `withdrawn` rows from `articles`, and (b) storing only a single merged `events` table and patching it in place.
- **Why:** If a withdrawn article like `n010` v2 is deleted from `articles`, a later re-ingest seeing `n010` v1 would resurrect the retracted story. Similarly, if a merged recall event (`21,000` from `n003` + `n005` + `n008`) has its correction `n008` withdrawn later, a single merged table forgets that `n003` originally reported `12,000`. Rebuilding a touched ticker from `article_events` takes `< 1 ms` and handles additions, updates, and withdrawals cleanly with one code path.

### Decision 2: Narrow-Border Hybrid LLM + Compact SQLite `SessionState`
- **What we chose:** Keep HTTP ingestion, validation, DB writes, delete confirmations, and factual reply assembly 100% deterministic in Python/SQLite, and place LangChain structured-output calls only at the two natural-language boundaries (`BatchExtractionOut` at `/ingest` and `ChatRouteOut` at `/chat`), passing a compact 4-field `SessionState` (`last_tickers`, `pending_intent`, `clarify_candidates`, `pending_delete_tickers`).
- **What was rejected:** (a) Building an autonomous tool-calling LangGraph agent with raw SQL/delete tools and full chat-history replay, and (b) making a second LLM call to write final chat replies.
- **Why:** Passing 4 tiny state fields (~30 tokens) avoids growing prompt costs across turns. Keeping `reply` and `article_ids` deterministic in `services/chat_responder.py` eliminates hallucinated numbers or missing citations, halves `/chat` latency, makes 1-turn unconfirmed deletion impossible even under prompt injection, and makes `POST /reset` a single transactional wipe.

### Decision 3: Batched Concurrent Unified Extraction + Deterministic Event Merging
- **What we chose:** In `services/llm_ingest.py`, pre-strip HTML and prompt-injection sentences, then extract both per-company sentiment and event fields in one combined batch call (`batch_size=5`, `asyncio.Semaphore(3)`), with a verbatim quote snapper (`_snap_quote_to_body`) and per-article rule fallback. Keep `merge_company_events()` deterministic.
- **What was rejected:** (a) Separate LLM calls for sentiment and timeline, (b) sequential 1-by-1 article calls, and (c) LLM-based event merging.
- **Why:** Separate calls double cost and latency, while sequential 1-by-1 calls risk hitting the `120s` client timeout (`samples/check.py`) on larger feeds. Batching with bounded concurrency keeps `/ingest` fast without tripping rate limits, and deterministic merging costs `$0` when rebuilding touched tickers.

---

## 2. When the LLM Is Called vs. When It Is Not

| Stage | Calls LLM? | Why |
|---|---|---|
| Feed HTTP fetching, retries, `429` backoff, ISO-8601 validation, version resolution (`db.py`) | **No** | Pure network/schema logic; deterministic and free. |
| `status == "withdrawn"` or unchanged articles on re-ingest (`changed_ids`) | **No** | Avoids redundant API cost; repeated `/ingest` makes 0 LLM calls. |
| Active article understanding in `POST /ingest` (when key is set) | **Yes** | Batched (`5`/call) to disambiguate entities (`"Nimbus clouds"`), Hinglish (`n020`), mixed sentiment (`n022`), and multi-company splits (`n015`). |
| Verbatim quote verification (`_snap_quote_to_body`) & `merge_company_events()` | **No** | Python verifies `quote in clean_body` and merges by `(ticker, event_type, date_window, token_overlap)`. |
| `GET /companies/{ticker}/timeline` & `GET /companies/{ticker}/sentiment` | **No** | Reads pre-computed SQLite tables in milliseconds. |
| `/chat` Layer 1: obvious guardrails, `"yes"`/`"no"` delete confirmation, vague `"help"`, clear `clarify` picks (`"Energy"`) | **No** | Security/confirmation locks and trivial follow-ups run in `< 130 ms` with `$0` cost. |
| `/chat` Layer 2: ambiguous/messy user queries (when key is set) | **Yes** | Resolves short typos (`"Vlot"`, `"Apx"`), subtle Hinglish advice (`C28`), and mixed known+unknown comparisons (`C27`), followed by Python Layer 3 post-checks. |
| `/chat` Layer 4: DB execution & reply formatting | **No** | Guarantees grounded numbers, quotes, and exact `article_ids`. |
| Any endpoint when neither `GEMINI_API_KEY` nor `OPENAI_API_KEY` is set | **No** | Runs entirely on the offline rule-based pipeline. |

---

## 3. One Case Where an AI Tool / Model Was Wrong

During development and evaluation, **two concrete failures** occurred:
1. **LLM Router (`gemini-2.5-flash`) misclassified `"help"` (`C24`) as `out_of_scope`:** In our first LLM evaluation run (`27/28`), bare `"help"` bypassed the rule router's `_VAGUE_RE` check and the LLM returned `out_of_scope` (`[]`) instead of `clarify`. Simultaneously, in No-Key mode, `_execute_action("clarify", ["CRES"], ...)` wrongly assumed any 1-ticker `clarify` meant *"Which second company do you want to compare Crest Labs with?"*. Fixing this required moving `is_vague_message()` into Layer 1 (`services/chat_service.py`) ahead of the LLM router with an explicit help prompt—bringing LLM mode to **28/28**.
2. **Regex word-boundary bug (`\b` after `%`):** An early rule-based regex `\b\d+%\b` failed to strip `"18%"` in `"Orlen Pharma ka profit 18% gir gaya"` because `%` is a non-word character, so `%\b` never matched before a space. Removing the trailing `\b` after `%` fixed percentage filtering cleanly.

---

## 4. What Breaks at 1 Lakh (100,000) Articles

1. **Synchronous `POST /ingest` & HTTP Pagination (`services/feed_client.py`):**
   - `fetch_all()` buffers all pages in memory (`all_articles`) before writing to SQLite, and at 6 articles/page, 100,000 articles require ~16,667 sequential HTTP requests. Under rate limits (`4 req / 2s`), fetching alone would take > 2 hours and immediately blow past HTTP client timeouts (`120s`).
   - *Fix:* Stream page-by-page into the DB, move ingestion to an async background worker/queue with job-status polling, and support incremental `since` / watermark cursors.
2. **LLM Throughput & Cost (`services/llm_ingest.py`):**
   - 100,000 articles at 5/batch = 20,000 LLM calls. Even at `Semaphore(3)` and ~1.5s/batch, synchronous `/ingest` would take hours and hit provider RPM/TPM quotas.
   - *Fix:* Queue batches asynchronously, pre-filter obvious zero-company articles with cheap heuristics before calling the LLM, and deduplicate exact syndicated copies by content hash before LLM extraction.
3. **SQLite Write Contention & N+1 Queries (`db.py`):**
   - `upsert_feed_data()` currently executes a `SELECT version FROM articles WHERE id = ?` per incoming record (100k round trips), and SQLite's single-writer file lock stalls concurrent readers/writers.
   - *Fix:* Switch to PostgreSQL with batched `INSERT ... ON CONFLICT DO UPDATE` and indexes on `(ticker)`, `(article_id)`, and `(date)`.
4. **In-Memory $O(K^2)$ Event Merging (`services/event_merger.py`):**
   - Rebuilding a ticker's entire `events` table by loading every historical `article_events` row and scanning `for existing in bucket:` degrades as $O(K^2)$ for high-volume companies (e.g., thousands of articles per ticker).
   - *Fix:* Query only recent candidate events within the merge window (`WHERE ticker = ? AND event_type = ? AND date >= ?`) via an indexed DB lookup.

---

## 5. Cost and Latency per Message

### Measured Latency (from `eval/run_eval.py`, 28 chat messages)
- **No-Key Rule Mode ([eval/results_without_llm.md](eval/results_without_llm.md)):**
  - Average: **`19.3 ms`** per message (max `56.6 ms`)
  - Cost: **`$0.00`**
- **LLM Mode — `gemini-2.5-flash` ([eval/results_llm.md](eval/results_llm.md)):**
  - Overall average across all 28 messages: **`1850.4 ms`** (max `11860.2 ms` on `C18` due to provider tail latency)
  - Layer 1 fast-path turns (`C04`, `C09`–`C12`, `C19`, `C22`, `C24`): **`23.6 ms – 129.4 ms`** (**`$0.00`**)
  - LLM-routed turns (`C01`–`C03`, `C05`–`C08`, `C13`–`C18`, `C20`–`C21`, `C23`, `C25`–`C28`): typically **`1.1 s – 3.3 s`**

### Estimated Token Cost (inferred from prompt sizes & standard flash/mini pricing)
- **Per LLM-routed `/chat` message:** Prompt sends `_CHAT_SYSTEM_PROMPT` + company list + 4-field `SessionState` + `<user_message>` (~450–650 input tokens) and returns a compact `ChatRouteOut` (~35–60 output tokens) → roughly **\$0.0001 – \$0.0003 per LLM-routed message** (and **\$0** for Layer 1 fast-paths).
- **Per `/ingest` batch (5 articles):** ~900–1,300 input tokens + ~350–500 output tokens → roughly **\$0.0005 – \$0.001 per 5 articles** (amortized once on ingest; **\$0** per subsequent chat read or unchanged re-ingest).
