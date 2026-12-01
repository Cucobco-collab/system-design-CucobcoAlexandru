# Feature Design Document: Market Data Ingestion, Validation & Freshness Pipeline

**Status:** Draft for Engineering Review  
**Parent Document:** [SYSTEM-DESIGN.md](./SYSTEM-DESIGN.md)  
**Scope:** Medium-Level Design for Market Data Collection, Validation, Storage, Caching, and Freshness Enforcement

---

## 1. Why This Feature Needs a Medium-Level Design

The Market Data Ingestion & Freshness Pipeline sits at the boundary between an unreliable, rate-limited external **Market Data Provider** and the Dashboard's read-heavy API tier. A simple cron script or CRUD endpoint is insufficient because:

1. **Cross-Component Coordination:** It spans 5 components—the external Provider, the Collector Worker, PostgreSQL Primary, Redis (L2), and API Instances (L1 + freshness evaluation).
2. **Data Correctness Hazards:** Provider glitches (negative prices, missing timestamps, out-of-order ticks) must never corrupt `accepted_prices` or cause the UI to display `0.00`.
3. **Strict Freshness SLA:** The system must guarantee that prices older than 15 minutes relative to the **provider's timestamp** are visibly flagged as stale, even if the Collector is crashing or the Provider is down.
4. **Restart Safety:** If the Collector crashes mid-batch, it must recover cleanly from a durable checkpoint without skipping symbols or overwriting newer data with older data.

---

## 2. Cross-Component Interactions

```mermaid
sequenceDiagram
    participant Sched as Collector Scheduler
    participant Worker as Market Data Collector
    participant Ext as Market Data Provider
    participant PG as PostgreSQL Primary
    participant Redis as Redis (L2 Cache)
    participant API as Dashboard API (L1 + Read Path)

    Sched->>Worker: Trigger poll cycle (every 60s during market hours)
    Worker->>PG: Load active symbols & last sync_checkpoint
    PG-->>Worker: Symbol batches (100/batch) + checkpoint cursor

    loop For each batch (respecting rate-limit token bucket)
        Worker->>Ext: GET /quotes?symbols=AAPL,MSFT,...
        Ext-->>Worker: 200 OK (quotes[] with price, change_pct, source_timestamp)
        Worker->>Worker: Validate payload (finite > 0, valid timestamp, monotonicity)
        Worker->>PG: BEGIN TX: Upsert accepted_prices (WHERE new_ts > old_ts)<br/>+ Log rejected rows to ingestion_quarantine<br/>+ Update sync_checkpoints -> COMMIT
        PG-->>Worker: Commit OK
        Worker->>Redis: Pipeline SET price:{symbol} (TTL 120s) + SET market:last_sync
    end

    Note over API,Redis: Concurrent User Read Path (GET /api/v1/stocks/{symbol})
    API->>Redis: GET price:AAPL (on L1 miss)
    Redis-->>API: {price, sourceTimestamp}
    API->>API: Evaluate freshnessStatus = (now_utc - sourceTimestamp > 15 min ? STALE : FRESH)
```

### Component Boundaries & Responsibilities
- **Market Data Collector:** Owns scheduling, upstream rate-limit pacing (token bucket), payload validation, transactional persistence to PostgreSQL Primary, and write-through updates to Redis.
- **PostgreSQL Primary:** Authoritative store for `accepted_prices`, `daily_price_history`, `sync_checkpoints`, and `ingestion_quarantine`.
- **Redis (L2):** Holds serialized JSON snapshots of the latest accepted price per symbol (`price:{symbol}`, TTL 120s) and a global heartbeat key (`market:last_sync`).
- **Dashboard API Instances:** Read-only consumers. Never call the Provider and never write to `accepted_prices`. Responsible for computing `freshnessStatus` at read time using `sourceTimestamp` (mapped from `source_timestamp`).

---

## 3. Stored Data, Correctness Rules, and Access Control

### Core Tables (PostgreSQL Primary)

| Table | Primary Key | Key Columns | Purpose |
| :--- | :--- | :--- | :--- |
| **`accepted_prices`** | `symbol` | `price_usd NUMERIC(14,4)`, `daily_change_pct NUMERIC(7,4)`, `source_timestamp TIMESTAMPTZ`, `fetched_at TIMESTAMPTZ` | Latest validated price per ticker. Only updated when a newer valid quote arrives. |
| **`daily_price_history`** | `(symbol, trade_date)` | `open_usd`, `high_usd`, `low_usd`, `close_usd`, `volume BIGINT` | End-of-day historical bars for Stock Detail charts. |
| **`sync_checkpoints`** | `pipeline_name` | `last_batch_cursor TEXT`, `last_success_at TIMESTAMPTZ`, `status TEXT` | Tracks the last committed batch so a restarted worker resumes cleanly. |
| **`ingestion_quarantine`** | `id BIGSERIAL` | `symbol`, `raw_payload JSONB`, `rejection_reason TEXT`, `received_at TIMESTAMPTZ` | Audit trail for rejected/anomalous provider records without blocking valid symbols in the same batch. |

### Correctness Rules (Invariants)
1. **Monotonic Timestamp Guard:** An upsert into `accepted_prices` **MUST** include `WHERE EXCLUDED.source_timestamp > accepted_prices.source_timestamp`. Out-of-order or replayed provider responses can never overwrite a newer accepted price.
2. **Strict Value Validation:** A quote is accepted **only if** `symbol` exists in `stocks`, `price_usd > 0` and is finite, and `source_timestamp` is present and not more than 5 minutes in the future (guards against provider clock corruption).
3. **No-Zero / No-Fabrication Rule:** If a symbol has never had an accepted price, it has no row in `accepted_prices`. The API returns `price: null, freshnessStatus: "UNAVAILABLE"`, never `0.00`.
4. **Read-Time Freshness Rule:** Staleness is **not** a static boolean written by the Collector (which would go stale if the Collector died). Instead, the API evaluates `freshnessStatus` (`"STALE"` if `now_utc - sourceTimestamp > 15 minutes`, else `"FRESH"`) on every read during market hours.

### Access Control Rules
- **Least-Privilege DB Roles:**
  - `collector_writer`: Granted `SELECT` on `stocks`, and `SELECT, INSERT, UPDATE` on `accepted_prices`, `daily_price_history`, `sync_checkpoints`, and `ingestion_quarantine`.
  - `api_reader`: Granted `SELECT` **only** on `stocks`, `accepted_prices`, and `daily_price_history` (routed to Read Replicas). Has **no** write privileges on market data tables.
- **Provider API Key Isolation:** The Market Data Provider API key is mounted exclusively in the Collector Worker's secret environment; API pods have no access to it.

---

## 4. Normal Path and Failure & Recovery Paths

### Normal Path (Happy Flow)
1. Every 60 seconds during US market hours (09:30–16:00 ET), the Collector loads active symbols in batches of 100.
2. For each batch, it acquires a token from its rate limiter and fetches quotes from the Market Data Provider (timeout: 5s).
3. Each quote passes schema, positivity, and timestamp validation.
4. The Collector executes a single PostgreSQL transaction: upserts valid rows into `accepted_prices` (with the monotonic timestamp guard) and updates `sync_checkpoints`.
5. After commit, the Collector pipelines `SET price:{symbol}` into Redis (TTL 120s).
6. API instances serve reads from L1 (10s TTL) $\rightarrow$ Redis (120s TTL) $\rightarrow$ PostgreSQL Read Replica, attaching `sourceTimestamp` and `freshnessStatus: "FRESH"`.

### Failure and Recovery Paths

#### Failure 1: Market Data Provider Outage (HTTP 429 / 5xx / Timeout)
- **Detection:** Batch request fails or times out after 5 seconds.
- **Handling:** Collector retries up to 3 times with exponential backoff + jitter (2s, 4s, 8s). On HTTP 429, it honors the `Retry-After` header. After 3 consecutive failed cycles, a **circuit breaker** opens for 60 seconds and emits a PagerDuty/ops alert.
- **User-Visible Effect & Recovery:** `accepted_prices` remains intact. When Redis keys expire after 120s, API instances fall back to PostgreSQL Read Replicas and continue serving the last accepted price. Once `now_utc - sourceTimestamp > 15 min`, the API automatically returns `freshnessStatus: "STALE"`. When the Provider recovers, the half-open circuit breaker succeeds, normal polling resumes, and `freshnessStatus` returns to `"FRESH"` automatically.

#### Failure 2: Corrupted or Anomalous Provider Payload
- **Detection:** A quote in a batch has `price_usd <= 0`, `null` timestamp, or a $> 50\%$ single-minute price jump (sanity check).
- **Handling:** The Collector **quarantines** the bad record into `ingestion_quarantine` with the rejection reason and continues processing the remaining 99 valid symbols in the same batch (no poison-pill crash).
- **User-Visible Effect & Recovery:** The affected ticker keeps its previous accepted price (and transitions to `freshnessStatus: "STALE"` if the anomaly persists $> 15$ minutes). Engineers inspect `ingestion_quarantine` to report the bad feed to the Provider.

#### Failure 3: Collector Worker Crash Mid-Batch
- **Detection:** Worker process terminates (OOM, deploy, node failure) before committing batch $K$.
- **Handling:** PostgreSQL automatically rolls back the uncommitted transaction for batch $K$. `sync_checkpoints` still points to batch $K-1$.
- **Recovery:** The orchestrator restarts the Collector container. It reads `sync_checkpoints`, resumes from batch $K$, and executes idempotent upserts. Any Redis keys that were not updated simply expire within 120s and refresh on the next cycle.

---

## 5. Two Viable Alternatives and Decision

### Candidate Approaches

| Dimension | Alternative 1: Scheduled Batch Polling + Transactional Checkpoints *(Selected)* | Alternative 2: Persistent WebSocket Stream + In-Memory Buffer + Periodic Flush |
| :--- | :--- | :--- |
| **Freshness** | Updates every 60s (well within the 15-min delayed-quote SLA). | Sub-second push updates (exceeds product requirement for delayed quotes). |
| **Upstream Rate Limits** | Predictable, bounded request rate ($\frac{\text{symbols}}{100}$ req/min). | Single persistent connection, but reconnect storms can trigger provider bans. |
| **Crash & Recovery** | Simple: resume from `sync_checkpoints` in PostgreSQL; zero lost state. | Complex: in-memory buffered ticks are lost on crash; requires backfill reconciliation. |
| **Validation & Backpressure** | Natural batch boundary makes atomic DB transactions and quarantine straightforward. | High-frequency ticks can overwhelm DB writes without complex windowing/deduplication. |
| **Operational Complexity** | Low: standard stateless HTTP client + cron/loop. | High: stateful long-lived sockets, heartbeats, reconnect state machines. |

### Decision
**Select Alternative 1 (Scheduled Batch Polling + Transactional Checkpoints + Write-Through to Redis).**

- **Deciding Reason:** Because the Dashboard displays **15-minute delayed quotes** (not real-time trading ticks), 60-second batch polling easily satisfies the freshness SLA while providing deterministic rate-limit control, atomic PostgreSQL checkpointing, and trivial crash recovery.
- **Explicit Negative Consequence:** Prices can be up to **60 seconds** older than the moment the Provider published them (plus up to 10–15 seconds of L1 cache TTL), meaning this pipeline cannot be reused as-is if a future version of the product introduces real-time sub-second streaming quotes.
