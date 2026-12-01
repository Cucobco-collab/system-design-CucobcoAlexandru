# Laboratorul 5: Modelează Dashboard-ul și definește-i API-ul

## Domeniu de aplicare

Această proiectare acoperă modelul logic al datelor și API-ul HTTP v1 pentru **Personal Investment Dashboard**, continuând arhitectura și cerințele din Laboratoarele 1–4:

- Consultarea generală a pieței, Acțiuni în tendințe (`trending`), filtrare și căutare după nume sau simbol.
- Detaliile unei Acțiuni, cele mai recente prețuri acceptate și istoricul zilnic al prețurilor.
- Citirea unui Watchlist privat, adăugarea unei Acțiuni și eliminarea unei Acțiuni.

**În afara domeniului:** comenzi de tranzacționare, dețineri (Holdings), profit și pierdere (P&L), streaming SSE și partajarea publică a Watchlist-ului.

---

## 1. Modelul datelor

Toate câmpurile stocate folosesc **`snake_case`**, câmpurile expuse prin API folosesc **`camelCase`**, iar câmpurile booleene au nume directe (ex. `active`, `accepted`). Tipurile SQL fizice, constrângerile și indexurile sunt lăsate pentru etapa ulterioară.

### 1.1 Entități stocate

#### 1. `stock`
- **Scop:** Catalogul acțiunilor suportate de Dashboard.
- **Identitate:** `stock_id` (identificator intern unic); cheie naturală unică: `symbol`.
- **Relații:** `1:N` cu `stock_price_snapshot`, `1:N` cu `daily_price_bar`, `1:N` cu `watchlist_item`.

| Câmp (`snake_case`) | Sens | Exemplu | Regulă valoare lipsă |
| --- | --- | --- | --- |
| `stock_id` | Identificator intern al acțiunii | `"stk_01J9A..."` | Obligatoriu (generat de server) |
| `symbol` | Simbolul bursier (majuscule) | `"AAPL"` | Obligatoriu, unic |
| `company_name` | Denumirea completă a companiei | `"Apple Inc."` | Obligatoriu |
| `exchange` | Bursa pe care este listată acțiunea | `"NASDAQ"` | Obligatoriu |
| `sector` | Sectorul economic | `"Technology"` | Opțional (`null` -> afișat ca `"Other"`) |
| `currency` | Moneda de cotație (ISO 4217) | `"USD"` | Obligatoriu |
| `active` | Indică dacă acțiunea este activă în catalog | `true` | Obligatoriu (implicit `true`) |
| `popularity_score` | Scor agregat de interes/vizualizări pentru ranking | `94.5` | Opțional (`null` tratat ca `0`) |
| `updated_at` | Momentul ultimei actualizări a metadatelor (UTC) | `"2026-04-14T12:00:00Z"` | Obligatoriu |

#### 2. `stock_price_snapshot`
- **Scop:** Păstrează prețurile de piață ingerate și validate de Collector (inclusiv ultimul preț acceptat per acțiune).
- **Identitate:** `snapshot_id` (identificator unic al înregistrării).
- **Relații:** Aparține exact unei entități `stock` (`N:1`).

| Câmp (`snake_case`) | Sens | Exemplu | Regulă valoare lipsă |
| --- | --- | --- | --- |
| `snapshot_id` | Identificator unic al snapshot-ului | `"snp_01J9B..."` | Obligatoriu |
| `stock_id` | Referință către `stock` | `"stk_01J9A..."` | Obligatoriu |
| `price` | Prețul de piață raportat de sursă | `227.45` | Obligatoriu (> 0 pentru a fi acceptat) |
| `previous_close` | Prețul de închidere din ședința anterioară | `223.10` | Opțional (`null` -> variația devine `null`) |
| `volume` | Volumul tranzacționat raportat | `48210340` | Opțional (`null` -> neafișat) |
| `source_timestamp` | Marcajul temporal al sursei (Market Data Provider, UTC) | `"2026-04-14T14:25:00Z"` | Obligatoriu; fără el prețul nu este acceptat |
| `ingested_at` | Momentul salvării în sistem (UTC) | `"2026-04-14T14:25:04Z"` | Obligatoriu |
| `accepted` | Indică dacă înregistrarea a trecut regulile de validare | `true` | Obligatoriu |

#### 3. `daily_price_bar`
- **Scop:** Istoricul zilnic OHLCV al prețurilor pentru grafice și analiză istorică.
- **Identitate:** `bar_id`; cheie compusă unică: `(stock_id, trading_date)`.
- **Relații:** Aparține exact unei entități `stock` (`N:1`).

| Câmp (`snake_case`) | Sens | Exemplu | Regulă valoare lipsă |
| --- | --- | --- | --- |
| `bar_id` | Identificator unic al barei zilnice | `"bar_01J9C..."` | Obligatoriu |
| `stock_id` | Referință către `stock` | `"stk_01J9A..."` | Obligatoriu |
| `trading_date` | Data ședinței de tranzacționare | `"2026-04-13"` | Obligatoriu |
| `open_price` | Prețul de deschidere | `221.80` | Obligatoriu |
| `high_price` | Prețul maxim al zilei | `224.50` | Obligatoriu |
| `low_price` | Prețul minim al zilei | `220.90` | Obligatoriu |
| `close_price` | Prețul de închidere | `223.10` | Obligatoriu |
| `volume` | Volumul total al zilei | `44120500` | Obligatoriu (>= 0) |
| `source_timestamp` | Marcajul temporal al sursei (UTC) | `"2026-04-13T20:05:00Z"` | Obligatoriu |
| `ingested_at` | Momentul salvării în sistem (UTC) | `"2026-04-13T20:10:00Z"` | Obligatoriu |

#### 4. `watchlist_item`
- **Scop:** Asociază o acțiune urmărită cu un Utilizator autentificat (identitate externă; nu există tabel local `user`).
- **Identitate:** `watchlist_item_id`; cheie unică de apartenență: `(owner_user_id, stock_id)`.
- **Relații:** Referă o identitate externă `external_user` (`owner_user_id`) și o entitate `stock` (`N:1`).

| Câmp (`snake_case`) | Sens | Exemplu | Regulă valoare lipsă |
| --- | --- | --- | --- |
| `watchlist_item_id` | Identificator unic al intrării din Watchlist | `"wli_01J9D..."` | Obligatoriu |
| `owner_user_id` | Identificatorul extern al Utilizatorului (claim `sub` din JWT) | `"usr_ext_98421"` | Obligatoriu (derivat exclusiv din autentificare) |
| `stock_id` | Referință către `stock` | `"stk_01J9A..."` | Obligatoriu |
| `created_at` | Momentul adăugării în Watchlist (UTC) | `"2026-04-14T14:27:12Z"` | Obligatoriu |

#### 5. `market_sync_run` (înregistrare internă de sincronizare)
- **Scop:** Audit și urmărirea stării sincronizărilor executate de Collector cu Market Data Provider.
- **Identitate:** `sync_run_id`.
- **Relații:** Entitate operațională independentă (nu este expusă clienților).

| Câmp (`snake_case`) | Sens | Exemplu | Regulă valoare lipsă |
| --- | --- | --- | --- |
| `sync_run_id` | Identificator unic al rulării | `"syn_01J9E..."` | Obligatoriu |
| `provider_name` | Numele furnizorului extern | `"MarketDataProvider"` | Obligatoriu |
| `started_at` | Momentul pornirii sincronizării (UTC) | `"2026-04-14T14:25:00Z"` | Obligatoriu |
| `finished_at` | Momentul finalizării (UTC) | `"2026-04-14T14:25:06Z"` | Opțional (`null` cât timp rulează) |
| `status` | Starea rulării (`running`, `succeeded`, `partial`, `failed`) | `"succeeded"` | Obligatoriu |
| `records_accepted` | Numărul de prețuri acceptate | `120` | Obligatoriu (implicit `0`) |
| `records_rejected` | Numărul de prețuri respinse la validare | `2` | Obligatoriu (implicit `0`) |
| `error_summary` | Rezumatul erorii în caz de eșec parțial/total | `null` | Opțional (`null` la succes) |

### 1.2 Valori derivate (nestocate), politica de actualitate și ordonarea `trending`

- **Valori derivate (calculate la citire / în stratul API):**
  - `priceChange = price - previous_close` (`null` dacă lipsește `previous_close` sau `price`).
  - `priceChangePercent = ((price - previous_close) / previous_close) * 100` (`null` dacă `previous_close` lipsește sau este `0`).
  - `freshnessStatus`:
    - `fresh` dacă există un snapshot acceptat și `now_utc - source_timestamp <= 15 minute` (conform politicii din Laboratorul 2).
    - `stale` dacă există un snapshot acceptat și `now_utc - source_timestamp > 15 minute`.
    - `unavailable` dacă nu există niciun snapshot acceptat cu `source_timestamp` valid (nu se afișează niciodată `0`).
  - `totalActiveStocks`, `advancers`, `decliners`, `unchanged`, `totalItems` (numărul de elemente din Watchlist).
- **Ordonarea listei `trending`:**
  - Include doar acțiunile cu `active = true` și cel puțin un `stock_price_snapshot` cu `accepted = true`.
  - Ordonare deterministă descrescătoare după `abs(priceChangePercent)` (combinată opțional cu `popularity_score`), cu departajare crescătoare după `symbol` (`A-Z`).

### 1.3 Diagrama Mermaid ER

```mermaid
erDiagram
    EXTERNAL_USER {
        string owner_user_id PK "Identitate externa (JWT sub)"
    }

    STOCK {
        string stock_id PK
        string symbol UK
        string company_name
        string exchange
        string sector
        string currency
        boolean active
        decimal popularity_score
        datetime updated_at
    }

    STOCK_PRICE_SNAPSHOT {
        string snapshot_id PK
        string stock_id FK
        decimal price
        decimal previous_close
        integer volume
        datetime source_timestamp
        datetime ingested_at
        boolean accepted
    }

    DAILY_PRICE_BAR {
        string bar_id PK
        string stock_id FK
        date trading_date
        decimal open_price
        decimal high_price
        decimal low_price
        decimal close_price
        integer volume
        datetime source_timestamp
        datetime ingested_at
    }

    WATCHLIST_ITEM {
        string watchlist_item_id PK
        string owner_user_id FK
        string stock_id FK
        datetime created_at
    }

    MARKET_SYNC_RUN {
        string sync_run_id PK
        string provider_name
        datetime started_at
        datetime finished_at
        string status
        integer records_accepted
        integer records_rejected
        string error_summary
    }

    STOCK ||--o{ STOCK_PRICE_SNAPSHOT : "are snapshot-uri de pret"
    STOCK ||--o{ DAILY_PRICE_BAR : "are istoric zilnic"
    STOCK ||--o{ WATCHLIST_ITEM : "este urmarita in"
    EXTERNAL_USER ||--o{ WATCHLIST_ITEM : "detine (privat)"
```

---

## 2. Endpoint-urile clientului și politicile API

### 2.1 Inventarul endpoint-urilor

| Acțiunea produsului | Metodă și cale cu versiune | Parametri sau corp | Succes | Regulă de acces |
| --- | --- | --- | --- | --- |
| Consultare generală a pieței + top trending | `GET /api/v1/market/overview` | Query: `trendingLimit` (1..20, implicit `5`) | `200 OK` | Public |
| Acțiuni în tendințe, filtrare și căutare după nume/simbol | `GET /api/v1/stocks` | Query: `q`, `sector`, `exchange`, `sort` (`trending`\|`symbol`\|`priceChangePercent`), `limit` (1..50, implicit `20`), `cursor` | `200 OK` | Public |
| Detaliile unei Acțiuni + cel mai recent preț acceptat | `GET /api/v1/stocks/{symbol}` | Path: `symbol` (`^[A-Z0-9.\-]+$`) | `200 OK` | Public |
| Istoricul zilnic al prețurilor | `GET /api/v1/stocks/{symbol}/history` | Path: `symbol`; Query: `from`, `to` (YYYY-MM-DD), `limit` (1..365, implicit `30`), `cursor` | `200 OK` | Public |
| Citirea Watchlist-ului privat | `GET /api/v1/watchlist` | Query: `limit` (1..50, implicit `20`), `cursor` | `200 OK` | Autentificat (`owner = auth.sub`) |
| Adăugarea unei Acțiuni în Watchlist | `POST /api/v1/watchlist/items` | Body JSON: `{"symbol": "AAPL"}` | `201 Created` | Autentificat (`owner = auth.sub`) |
| Eliminarea unei Acțiuni din Watchlist | `DELETE /api/v1/watchlist/items/{symbol}` | Path: `symbol` | `204 No Content` | Autentificat (`owner = auth.sub`) |

### 2.2 Structură unică JSON pentru erori

Toate erorile (`400`, `401`, `403`, `404`, `409`, `429`, `503`) folosesc o singură structură JSON. Pentru date de intrare invalide se returnează întotdeauna **`400 Bad Request`**.

```json
{
  "error": {
    "code": "INVALID_INPUT",
    "message": "Cererea conține parametri sau câmpuri invalide.",
    "details": [
      {
        "field": "query.limit",
        "issue": "Input should be less than or equal to 50"
      }
    ],
    "requestId": "req_01J9X7K2M4"
  }
}
```

### 2.3 Exemple JSON reprezentative (`camelCase`)

**1. Pagină filtrată (`GET /api/v1/stocks?sector=Technology&sort=trending&limit=20`) — `200 OK`:**

```json
{
  "items": [
    {
      "symbol": "AAPL",
      "companyName": "Apple Inc.",
      "exchange": "NASDAQ",
      "sector": "Technology",
      "active": true,
      "priceSummary": {
        "price": "227.45",
        "previousClose": "223.10",
        "priceChange": "4.35",
        "priceChangePercent": "1.95",
        "currency": "USD",
        "sourceTimestamp": "2026-04-14T14:25:00Z",
        "freshnessStatus": "fresh"
      }
    }
  ],
  "page": {
    "limit": 20,
    "nextCursor": "eyJvZmZzZXQiOjIwfQ==",
    "hasMore": true
  }
}
```

**2. Rezultat gol (`GET /api/v1/stocks?q=ZZZZ&limit=20`) — `200 OK`:**

```json
{
  "items": [],
  "page": {
    "limit": 20,
    "nextCursor": null,
    "hasMore": false
  }
}
```

**3. Adăugare în Watchlist (`POST /api/v1/watchlist/items`) — Cerere (fără câmpuri controlate de server precum `ownerUserId` sau `addedAt`):**

```json
{
  "symbol": "AAPL"
}
```

**Răspuns (`201 Created`):**

```json
{
  "symbol": "AAPL",
  "companyName": "Apple Inc.",
  "addedAt": "2026-04-14T14:27:12Z",
  "priceSummary": {
    "price": "227.45",
    "previousClose": "223.10",
    "priceChange": "4.35",
    "priceChangePercent": "1.95",
    "currency": "USD",
    "sourceTimestamp": "2026-04-14T14:25:00Z",
    "freshnessStatus": "fresh"
  }
}
```

### 2.4 Politici API comune

1. **Versionare:**
   - **Locul versiunii:** prefix în calea URL (`/api/v1/...`).
   - **Schimbare compatibilă:** adăugarea unui câmp opțional nou în răspuns (ex. `marketCap` în `StockDetailResponse`) sau a unui parametru query opțional nou.
   - **Schimbare incompatibilă (breaking):** redenumirea/eliminarea unui câmp existent (ex. `priceSummary` -> `quote`), schimbarea tipului unui câmp sau transformarea unui parametru opțional în obligatoriu — necesită `/api/v2/...`.
2. **Autentificare și controlul accesului:**
   - Mecanism: `Authorization: Bearer <JWT>` emis de un furnizor extern de identitate (OIDC/OAuth2).
   - Identitatea proprietarului (`owner_user_id`) este extrasă exclusiv din claim-ul `sub` al token-ului validat, niciodată din path sau body. Fiecare citire sau modificare din `/api/v1/watchlist*` filtrează și verifică apartenența pe `owner_user_id = auth.sub`.
3. **Paginare și limite de frecvență (`429`):**
   - **Paginare:** cursor opac (`cursor` + `limit` mărginit: `1..50` pentru liste de acțiuni/Watchlist, `1..365` pentru istoric zilnic). Răspunsul include obiectul `page: { limit, nextCursor, hasMore }`.
   - **Rate limiting (`429 Too Many Requests`):** răspunsul include antetul `Retry-After` (secunde) și corpul JSON standard de eroare (`code: "RATE_LIMITED"`). Clientul oprește reîncercările imediate, așteaptă cel puțin durata `Retry-After` (cu jitter) și afișează un mesaj clar utilizatorului.

### 2.5 Integrările Collector și cache-ul

- **Apelurile către Collector** (sincronizarea prețurilor și a barelor zilnice de la Market Data Provider, salvarea `market_sync_run`) sunt **integrări interne server-to-server / job-uri planificate**, fără endpoint-uri publice pentru client.
- **Copiile din cache** (L1 in-memory și L2 Redis din Laboratorul 4) sunt transparente pentru client și nu necesită endpoint-uri dedicate.

---

## 3. Generarea și inspectarea OpenAPI

### 3.1 Fișiere sursă și dependențe

- Definițiile sursă (rute, modele Pydantic `camelCase`, validări, handler custom `RequestValidationError -> 400`, autentificare `HTTPBearer`, exemple și handler-e marcate explicit `STUB`): [api/main.py](./api/main.py).
- Dependențe Python: [api/requirements.txt](./api/requirements.txt) (`fastapi==0.115.6`, `pydantic==2.10.4`, `uvicorn==0.34.0`).
- Documentul generat: [openapi.json](./openapi.json).

### 3.2 Comanda de generare

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r api/requirements.txt
python3 -c "import json; from api.main import app; open('openapi.json', 'w').write(json.dumps(app.openapi(), indent=2, ensure_ascii=False) + '\n')"
```

### 3.3 Înregistrarea verificării OpenAPI

Documentul generat `openapi.json` a fost inspectat și comparat cu inventarul din Secțiunea 2:

- **Toate cele 7 căi** (`/api/v1/market/overview`, `/api/v1/stocks`, `/api/v1/stocks/{symbol}`, `/api/v1/stocks/{symbol}/history`, `/api/v1/watchlist`, `/api/v1/watchlist/items`, `/api/v1/watchlist/items/{symbol}`) sunt prezente cu metodele, parametrii și codurile de stare așteptate (`200`, `201`, `204`, `400`, `401`, `403`, `404`, `409`, `429`, `503`).
- **Modelele JSON** folosesc `camelCase` (`companyName`, `priceSummary`, `sourceTimestamp`, `freshnessStatus`, `nextCursor`, `requestId`) și exclud câmpurile controlate de server din `AddWatchlistItemRequest`.
- **Autentificarea:** schema `HTTPBearer` este atașată exclusiv endpoint-urilor `/api/v1/watchlist*`.
- **Validarea `400`:** handler-ul `validation_exception_handler` suprascrie răspunsul implicit `422` al FastAPI cu `400 Bad Request` în formatul `ErrorResponse`.

---

## 4. Fluxul clientului

```text
Open trending Stocks -> open one Stock for more market data -> add it to Watchlist
```

- **URL de bază:** `https://api.dashboard.example.com`
- **Autentificare:** Public pentru pașii 1–3; `Authorization: Bearer <JWT>` pentru pasul 4.

### Ordinea apelurilor

1. **Încărcare listă trending:** `GET /api/v1/stocks?sort=trending&limit=20`
   - *Răspuns `200 OK`:* lista de acțiuni (`items` cu `AAPL`, `priceSummary`, `freshnessStatus: "fresh"`, `page`).
2. **Deschidere detalii Acțiune (`AAPL`):** `GET /api/v1/stocks/AAPL`
   - *Răspuns `200 OK`:* `StockDetailResponse` cu prețul curent acceptat, volumul și `sourceTimestamp`.
3. **Încărcare istoric zilnic pentru graficul din ecranul de detalii:** `GET /api/v1/stocks/AAPL/history?limit=30` (apelat în paralel cu pasul 2)
   - *Răspuns `200 OK`:* `StockHistoryResponse` cu barele OHLCV pentru ultimele 30 de zile.
4. **Adăugare în Watchlist:** `POST /api/v1/watchlist/items` cu header `Authorization: Bearer <JWT>` și corp `{"symbol": "AAPL"}`
   - *Răspuns `201 Created`:* `WatchlistItemResponse` confirmând adăugarea `AAPL` în Watchlist-ul utilizatorului.

### Stările interfeței (UI)

| Stare | Ce afișează UI-ul |
| --- | --- |
| **Încărcare (Loading)** | Skeleton cards pentru lista trending și ecranul de detalii; butonul „Add to Watchlist” devine dezactivat cu indicator de progres în timpul `POST`. |
| **Succes (Success)** | Lista trending cu preț, variație procentuală și etichetă de actualitate (dacă `freshnessStatus == "stale"`, afișează badge „Delayed” + `sourceTimestamp`); pe ecranul de detalii afișează graficul istoric; după `201`, butonul trece în starea „In Watchlist”. |
| **Listă goală (Empty)** | Pentru `items: []`, afișează mesajul „Nu există acțiuni care să corespundă criteriilor curente” și opțiunea de resetare a filtrelor (sau „Nu există istoric zilnic disponibil” pe grafic). |
| **Eroare (Error)** | `401`: redirecționare către autentificare; `409`: confirmă că acțiunea este deja în Watchlist; `429`: banner „Prea multe cereri, reîncearcă în X secunde”; `400`/`503`/timeout: mesaj de eroare cu buton „Reîncearcă” fără a șterge datele deja afișate. |
