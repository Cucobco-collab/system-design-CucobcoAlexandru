# System Design Document: Personal Investment Dashboard

**Status:** Draft for Engineering Review  
**Scope:** Whole-System High-Level Design (v1.0)  
**Target Audience:** Backend, Frontend, and Platform Engineers

---

## 1. Problem and Scope

### Product Promise
The Personal Investment Dashboard helps individual investors solve the problem of tracking fragmented investments and market movements across multiple sources, providing a single, clear, consolidated view of market prices, daily price history, and personal watchlists.

### Actors and Stakeholders
- **Individual Investor (Direct Human Actor / User):** Views market overview, trending stocks, filtered/searched tickers, stock details with delayed prices and daily history, and manages a private watchlist.
- **Market Data Provider (External System):** Supplies delayed market prices, daily OHLCV history, and ticker metadata via a rate-limited HTTP API.
- **Identity Provider / Auth Service (External/Platform Dependency):** Authenticates Users and issues signed session tokens (JWT) so private watchlists remain isolated per User.
- **Other Stakeholders:** Product Manager (roadmap & release scope), Financial Regulator (compliance disclaimers), Support Team (incident triage).

### Goals (User-Visible Results)
1. Users can browse a Market Overview, Trending Stocks, and filter or search tickers by symbol, sector, or name.
2. Users can inspect a Stock Detail page showing the latest accepted delayed price, daily percentage change, and daily price history.
3. Authenticated Users can read, add to, and remove stocks from their private Watchlist with immediate read-your-own-writes visibility.
4. Users can always verify the exact provider timestamp of displayed prices and see a clear staleness indicator when data is older than 15 minutes.

### Non-Goals (Excluded from v1.0)
1. **No Trade Execution:** The Dashboard will not execute buy, sell, or transfer orders.
2. **No Brokerage / Bank Aggregation:** The Dashboard will not connect to external brokerages or bank accounts to pull live transactions.
3. **No Automated Financial Advice:** The Dashboard will not generate personalized investment recommendations or portfolio optimization advice.
4. **No Multi-Currency Conversion:** v1.0 displays prices in the single base currency returned by the Market Data Provider (USD).

### Main Constraints
- **Upstream Rate Limits & Delay:** The Market Data Provider enforces strict API rate limits and publishes prices with up to a 15-minute delay; client requests must never proxy directly to the provider.
- **Display-Only Compliance:** All market data views must include a "Not financial advice" disclaimer and display the provider's timestamp.
- **Read-Heavy Workload:** Reads outnumber writes by more than 20:1, with sharp traffic spikes at US market open (09:30 ET).

---

## 2. Functional Requirements

Requirements follow RFC 2119 keywords (`MUST`, `SHOULD`, `MUST NOT`) to define observable system behavior.

### MUST
- **FR-1 (Market Discovery):** The system `MUST` serve Market Overview, Trending Stocks, sector/category filtering, and prefix/symbol search with deterministic pagination.
- **FR-2 (Stock Detail & History):** The system `MUST` return the latest accepted delayed price, daily change percentage, and daily historical price series for any supported ticker.
- **FR-3 (Private Watchlist CRUD):** Authenticated Users `MUST` be able to read their Watchlist, add valid tickers, and remove existing tickers.
- **FR-4 (Watchlist Isolation):** The system `MUST` enforce strict ownership checks so that every Watchlist read or mutation is scoped exclusively to the authenticated User's identity.
- **FR-5 (Data Freshness & Staleness):** Every price response `MUST` include the Market Data Provider's timestamp (`sourceTimestamp`). If the price is older than 15 minutes relative to provider time, the response `MUST` flag it as stale (`freshnessStatus: "STALE"`) for visible UI indication.
- **FR-6 (Ingestion Validation):** The system `MUST` validate incoming provider payloads (non-negative finite prices, valid ticker, present timestamp) before accepting them into durable storage.
- **FR-7 (Safe Retries):** Watchlist add and remove operations `MUST` be idempotent so retried client requests after a lost response do not create duplicate entries or corrupt state.

### SHOULD
- **FR-8 (Graceful Degradation):** During a Market Data Provider outage, the system `SHOULD` continue serving the last accepted stored prices with a visible staleness indicator rather than returning HTTP 5xx errors.
- **FR-9 (Search Responsiveness):** Ticker search `SHOULD` return results for partial symbol or company name matches within the standard read latency budget.
- **FR-10 (Invalid Ticker Feedback):** When a User attempts to add an unsupported ticker to their Watchlist, the system `SHOULD` return HTTP 404/422 with a clear error message and leave the Watchlist unchanged.

### MUST NOT
- **FR-11 (No Silent Zeroes):** The system `MUST NOT` display `0.00` or fabricate a price when no accepted price exists for a ticker; it must explicitly mark the price as unavailable.
- **FR-12 (No Direct Client-to-Provider Coupling):** User HTTP requests `MUST NOT` trigger synchronous calls to the external Market Data Provider.
- **FR-13 (No Cross-User Leakage):** Cached responses `MUST NOT` mix private Watchlist data with shared public market data keys.

---

## 3. Quality and Workload

Targets are carried forward from the Lab 2 capacity and quality model.

### Quality Targets

| Quality Attribute | Measure | Target | Operating Condition |
| :--- | :--- | :--- | :--- |
| **Read Latency (p95)** | Within-system server boundary (first request byte to last response byte) | **$\le 2\,000\text{ ms}$** (HTTP 504 at boundary) | Steady and market-open peak read workload across all 6 read endpoints |
| **Read Latency (p50)** | Within-system server boundary | **$\le 300\text{ ms}$** *(design assumption)* | Normal steady-state load with warm caches |
| **Availability (Market Hours)** | Fraction of 1-minute intervals where $\ge 1$ read endpoint succeeds within latency target | **99.9%** ($\approx 8\text{ min } 11\text{ s}$ downtime budget / 30 days) | NYSE/NASDAQ regular hours: 09:30–16:00 ET, Mon–Fri excl. US holidays |
| **Availability (Off-Market)** | Same usability definition | **99.0%** ($\approx 5\text{ h } 50\text{ min}$ downtime budget / 30 days) | All calendar time outside regular US market hours |
| **Price Freshness** | Age of displayed price relative to `sourceTimestamp` | **$\le 15\text{ minutes}$** (`freshnessStatus: "STALE"` badge if exceeded) | Normal Market Data Provider operation during market hours |
| **Watchlist Consistency** | Read-your-own-writes after HTTP 2xx write confirmation | **100% immediate** for the same User session | Same authenticated session; cross-device sync is eventually consistent |

### Workload Estimates

Using the Lab 2 steady-state formula $\text{RPS} = \text{Concurrent Users} \times \text{Share} \times \frac{\text{Actions}}{\text{Seconds}}$:

| Endpoint | 300 Users (Steady) | 3,000 Users (Steady) | 30,000 Users (Steady) | Market-Open Peak (3,000 Users, $3\times$ burst) |
| :--- | :---: | :---: | :---: | :---: |
| **Overview** | 7.0 RPS | 70.0 RPS | 700.0 RPS | 210.0 RPS |
| **Filter** | 7.5 RPS | 75.0 RPS | 750.0 RPS | 225.0 RPS |
| **Stock Price** | 60.0 RPS | 600.0 RPS | 6,000.0 RPS | 1,800.0 RPS |
| **History** | 0.2 RPS | 2.0 RPS | 20.0 RPS | 6.0 RPS |
| **Watchlist (Reads)** | 3.0 RPS | 30.0 RPS | 300.0 RPS | 90.0 RPS |
| **Search** | 1.5 RPS | 15.0 RPS | 150.0 RPS | 45.0 RPS |
| **Total Read RPS** | **79.2 RPS** | **792.0 RPS** | **7,920.0 RPS** | **2,376.0 RPS** |

### Key Assumptions
1. **Target Launch Scale:** v1.0 is sized for **3,000 concurrent Users** (792 steady RPS, ~2,400 peak RPS) with horizontal scaling headroom to 30,000 concurrent Users.
2. **Write-to-Read Ratio:** Watchlist mutations represent $< 5\%$ of total traffic ($\le 40\text{ RPS}$ at 3,000 Users).
3. **Hot-Key Distribution:** Stock Price reads follow a Zipfian distribution—the top 100 trending tickers account for $> 70\%$ of price read traffic, making L1/L2 caching highly effective.

---

## 4. Architecture

### System View (C4 System Context)

```mermaid
flowchart TD
    classDef person fill:#08427b,color:#fff,stroke:#052e56,stroke-width:2px
    classDef system fill:#1168bd,color:#fff,stroke:#0b4884,stroke-width:2px
    classDef external fill:#6c757d,color:#fff,stroke:#495057,stroke-width:2px

    User["Individual Investor<br/>(Web / Mobile Browser)"]:::person
    Dashboard["Personal Investment Dashboard<br/>(System Boundary)"]:::system
    Provider["Market Data Provider<br/>(External Delayed Quotes & History API)"]:::external
    IdP["Identity Provider<br/>(External OAuth2 / OIDC Auth)"]:::external

    User -->|"HTTPS: Browse market, view prices,<br/>manage private Watchlist"| Dashboard
    Dashboard -->|"HTTPS: Scheduled batch poll<br/>for quotes & daily history"| Provider
    Dashboard -->|"HTTPS: Verify JWT /<br/>authenticate User sessions"| IdP
```

### Container View (Overview)

```mermaid
flowchart LR
    classDef client fill:#08427b,color:#fff,stroke:#052e56
    classDef app fill:#1168bd,color:#fff,stroke:#0b4884
    classDef store fill:#2e7d32,color:#fff,stroke:#1b5e20
    classDef ext fill:#6c757d,color:#fff,stroke:#495057

    Client["Web / Mobile Client"]:::client
    LB["Load Balancer &<br/>API Gateway"]:::app

    subgraph AppTier["Stateless Application Tier (Horizontally Scaled)"]
        API["Dashboard API Instances (N)<br/>+ Local In-Memory Cache (L1)"]:::app
    end

    Worker["Market Data Collector<br/>(Background Worker)"]:::app
    Redis[("Redis Cluster<br/>Shared Cache (L2)")]:::store
    PGPrimary[("PostgreSQL Primary<br/>(Source of Truth: Writes)")]:::store
    PGReplica[("PostgreSQL Read Replicas<br/>(Read Scaling)")]:::store
    Provider["Market Data Provider<br/>(External API)"]:::ext

    Client -->|"HTTPS / JSON"| LB
    LB --> API

    API -->|"1. L2 Cache lookup"| Redis
    API -->|"2. Public reads & History"| PGReplica
    API -->|"3. Watchlist writes &<br/>session RYW reads"| PGPrimary

    Worker -->|"Poll batches (60s)"| Provider
    Worker -->|"Validate & upsert<br/>accepted prices + checkpoints"| PGPrimary
    Worker -->|"Write-through hot prices"| Redis
    PGPrimary -->|"Async streaming replication"| PGReplica
```

### Container Responsibilities

| Container | Responsibility |
| :--- | :--- |
| **Load Balancer / API Gateway** | TLS termination, per-client rate limiting, JWT signature validation, and health-checked routing to API instances. |
| **Dashboard API Instances (N)** | Stateless HTTP/JSON handlers for Overview, Filter, Search, Stock Detail, History, and Watchlist. Holds a short-TTL (5–15s) **L1 local memory cache** for hot public quotes to absorb market-open bursts. |
| **Market Data Collector** | Isolated background worker that polls the Market Data Provider on a schedule, validates payloads, persists accepted prices and sync checkpoints, and updates Redis. |
| **Redis (L2 Shared Cache)** | Shared cache for latest accepted prices (`price:{symbol}`), trending lists, and paginated filter/search results (TTL 30–120s). Reduces read load on PostgreSQL by $> 85\%$. |
| **PostgreSQL Primary** | Authoritative transactional store for all writes: Watchlist mutations, accepted market prices, daily history, and collector sync checkpoints. |
| **PostgreSQL Read Replicas** | Serves cache-miss reads for Market Overview, Filter, Search, and Daily Price History so analytical/list queries do not contend with Watchlist writes. |

### State Settlement Summary (Source of Truth)
- **Authoritative State (PostgreSQL Primary):**
  - `watchlists` & `watchlist_items`: Settles User ownership and membership of private watchlists.
  - `stocks`, `accepted_prices`, `daily_price_history`: Settles the canonical, validated market data that the Dashboard is allowed to display.
  - `sync_checkpoints`: Settles the last committed ingestion cursor so restarts never skip or corrupt market updates.
- **Derived / Disposable State (Redis & L1 Local Cache):** Never authoritative. If flushed or restarted, all entries are safely rebuilt from PostgreSQL without data loss.

---

## 5. Main Flow and Failures

### Main User Journey: Add Stock to Private Watchlist and Verify Immediately

```mermaid
sequenceDiagram
    actor User
    participant API as Dashboard API
    participant PG as PostgreSQL Primary
    participant Redis as Redis (L2 Cache)

    User->>API: POST /api/v1/watchlist/items {symbol: "AAPL"} (JWT + Idempotency-Key)
    API->>API: Verify JWT & extract user_id
    API->>PG: Validate symbol exists in stocks & INSERT INTO watchlist_items ON CONFLICT DO NOTHING
    PG-->>API: Commit OK (201 Created / 200 OK)
    API-->>User: 201 Created (Write Confirmed - Success Point)

    Note over User,API: Immediate Read-Your-Own-Writes (Same Session)
    User->>API: GET /api/v1/watchlist (JWT)
    API->>PG: SELECT symbols FROM watchlist_items WHERE user_id = $1 (Primary read for RYW)
    PG-->>API: ["AAPL", "MSFT"]
    API->>Redis: MGET price:AAPL price:MSFT
    Redis-->>API: Cached accepted prices + sourceTimestamp
    API-->>User: 200 OK (Watchlist with AAPL, prices, sourceTimestamp, and freshnessStatus)
```

- **Success Point:** The `POST /api/v1/watchlist/items` transaction commits on PostgreSQL Primary and returns HTTP 201/200 to the User. From this moment, the User's next `GET /api/v1/watchlist` in the same session reads from PostgreSQL Primary (bypassing replica lag) and is guaranteed to include `AAPL`.

### User-Visible Results of Dependency Failures

| Failed Dependency | System Behavior | User-Visible Result |
| :--- | :--- | :--- |
| **Market Data Provider (Outage / 429)** | Collector backs off and opens circuit breaker; API continues reading last `accepted_prices` from Redis / PostgreSQL. | Prices remain visible with last known values; once `sourceTimestamp` is $> 15\text{ min}$ old, API returns `freshnessStatus: "STALE"` and UI displays a **"Delayed / Stale Data"** badge with the exact last-sync timestamp. Never shows `0.00`. |
| **Redis (L2 Cache Outage)** | API catches Redis timeout ($\le 100\text{ ms}$) and falls back to L1 local cache and PostgreSQL Read Replicas. | Dashboard stays functional; p95 read latency increases temporarily (higher DB load), but responses still complete within the $2\,000\text{ ms}$ budget at 3,000 Users. |
| **PostgreSQL Primary (Outage)** | Watchlist writes fail fast with HTTP 503 (`Retry-After`); public market reads continue serving from Redis and Read Replicas. | User sees **"Unable to save Watchlist changes right now. Please retry."** while Market Overview and Stock Details remain readable. |

---

## 6. Solutions and Decision

### Candidate Whole-System Arrangements

| Criterion | Option A: Decoupled Collector + PG Primary/Replicas + L1/L2 Cache *(Selected)* | Option B: On-Demand Provider Proxy + Single PG + Redis Only |
| :--- | :--- | :--- |
| **Read Latency (p95 $\le 2\,000\text{ ms}$)** | **High confidence:** Hot quotes served from L1/L2 in $< 20\text{ ms}$; zero external HTTP calls on read path. | **At risk:** Cache misses block User requests on external provider latency and timeouts. |
| **Provider Rate Limits** | **Protected:** Collector polls in fixed batches independent of User count (scales to 30,000+ Users). | **Fragile:** Traffic spikes or cache stampedes exhaust provider quota and cause cascading HTTP 429s. |
| **Availability (99.9% Market Hours)** | **High:** Provider outages degrade freshness gracefully; Read Replicas isolate public reads from writes. | **Low:** Provider downtime directly causes read failures for uncached tickers; single DB is a bottleneck. |
| **Watchlist RYW Consistency** | **Guaranteed:** Watchlist reads route to Primary; public reads route to Replicas/Caches. | **Guaranteed:** Single DB simplifies consistency, but write/read contention grows with scale. |
| **Operational Complexity** | **Higher:** Requires managing a background worker, replication lag awareness, and two cache tiers. | **Lower:** Fewer moving parts; simpler initial deployment. |

### Decision
**Select Option A (Decoupled Collector + PostgreSQL Primary/Replicas + L1/L2 Cache).**

- **Deciding Reason:** Decoupling User reads from the external Market Data Provider is the only way to simultaneously satisfy the 99.9% market-hours availability target, the $\le 2\,000\text{ ms}$ p95 latency target during market-open bursts, and strict upstream API rate limits.
- **Explicit Negative Consequence:** Introducing a two-tier cache (L1 local memory + Redis) and asynchronous Read Replicas increases operational complexity—specifically, engineers must enforce strict routing rules (Watchlist reads to Primary, public reads to Replicas) and accept up to 15 seconds of minor price-display variance between different API instances due to L1 TTL expiry.

---

## 7. Risks and Open Questions

| # | Risk / Open Question | Impact | Owner | Next Action | Resolution Deadline |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **R-1** | **Provider rate-limit tier & batch size:** Exact requests/minute and max symbols per batch are not yet contractually confirmed. | Could force slower polling intervals and threaten the 15-min freshness SLA. | Backend Lead | Confirm commercial tier limits with Market Data Provider and size Collector batch schedule. | Before Sprint 2 (Collector implementation) |
| **R-2** | **PostgreSQL Read Replica lag during bulk history ingest:** End-of-day history writes could spike replication lag. | Delayed visibility of daily charts on Read Replicas. | Platform / DBA | Benchmark bulk upsert batching (e.g., 500 rows/tx) and set replica lag alert at $> 5\text{ s}$. | Before Load Test Milestone |
| **R-3** | **L1 Cache memory sizing & stampede:** Unbounded local caches could cause OOM on API pods. | Pod restarts during market open, risking 99.9% availability. | Backend Engineer | Bound L1 cache to LRU max 5,000 entries with jittered 10–15s TTL and single-flight coalescing. | Before Beta Release |
| **Q-1** | **Cross-device Watchlist consistency:** Should v1.1 support real-time sync across multiple devices for the same User? | Currently out of scope (same-session RYW only); may become a UX complaint. | Product Manager | Validate with early beta users whether pull-to-refresh is sufficient for v1.0. | 2 weeks post-Beta launch |
| **Q-2** | **US Market Holiday calendar source:** How will the Collector and availability alerts know early-close days and holidays? | False staleness alerts or wasted polling quota on closed market days. | Platform Engineer | Select an authoritative exchange calendar library or provider endpoint for market-hours scheduling. | Before Production Launch |
