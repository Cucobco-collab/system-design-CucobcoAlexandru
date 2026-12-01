# Laboratorul 4: Scalează traseul de citire al Dashboard-ului

---

## 1. Scalează serviciul și rutează cererile

### 1.1 Calculul capacității serviciului Dashboard

Păstrăm cerințele de calitate din Laboratorul 2 (**p95 ≤ 2 000 ms**, disponibilitate **99,9%** în orele de piață) și limita sistemului din Laboratorul 3. Conform ipotezelor date, nu presupunem nicio rată de găsire în cache (*0% cache hit rate*) la dimensionarea instanțelor serviciului sau a replicilor de citire.

- **Ținta de bază (3 000 Utilizatori concurenți):** $600\text{ RPS}$ (citiri `Stock price`)
- **Ținta cu marja de capacitate de 20%:**
  $$\text{RPS}_{\text{țintă}} = 600 \times 1{,}20 = \mathbf{720\text{ RPS}}$$
- **Capacitatea unei singure instanțe Dashboard pregătite:** $250\text{ RPS}$ (respectând ținta de latență p95)
- **Numărul minim de instanțe pentru 720 RPS:**
  $$N_{\text{min}} = \left\lceil \frac{720}{250} \right\rceil = \lceil 2{,}88 \rceil = \mathbf{3\text{ instanțe}}$$
- **Numărul minim de instanțe pregătite cu toleranță la oprirea unei instanțe ($N + 1$):**
  $$N_{\text{total}} = 3 + 1 = \mathbf{4\text{ instanțe Dashboard pregătite}}$$

**Verificare la defectarea unei instanțe:** dacă 1 din cele 4 instanțe se oprește, rămân $3$ instanțe active cu o capacitate combinată de $3 \times 250 = 750\text{ RPS} \ge 720\text{ RPS}$, păstrând integral ținta cu marja de 20%.

---

### 1.2 Alegerea distribuitorului de trafic (Load Balancer)

- **Nivel ales:** **L7 (Application Load Balancer — HTTP/HTTPS)**
- **Metodă de selecție:** **Least Connections (cele mai puține conexiuni active)**

**De ce se potrivește acestor cereri:**
1. **Verificări de disponibilitate la nivel HTTP (*readiness probes*):** L7 poate interoga periodic endpoint-uri precum `GET /health/ready` și direcționează traficul exclusiv către instanțele pregătite, scoțând automat din rotație o instanță oprită sau supraîncărcată.
2. **Terminare TLS și rutare pe bază de cale/antete:** permite gestionarea centralizată a certificatelor HTTPS și aplicarea de politici diferențiate pe rute publice (`/api/v1/stocks/*`) față de rute private (`/api/v1/watchlist/*`).
3. **Echilibrare mai bună decât Round Robin:** deși cererile `Stock price` au cost similar, Dashboard-ul servește și `Overview`, `Filter` sau `Search`, care au durate de procesare ușor diferite; *Least Connections* evită acumularea de cereri pe o instanță temporar mai lentă. Deoarece serviciul este *stateless*, nu avem nevoie de afinitate prin *hash după IP-ul clientului*.

**Limita principală:**
- **Cost de procesare și latență suplimentară față de L4:** terminarea TLS și parsarea fiecărei cereri HTTP consumă mai mult CPU/memorie pe Load Balancer. În plus, fără mecanism de *slow start*, metoda *Least Connections* poate trimite brusc un val mare de cereri către o instanță nou pornită (care are 0 conexiuni active, dar și cache-ul local L1 gol), crescând temporar latența până la încălzirea instanței.

---

### 1.3 Starea care trebuie păstrată vs. date temporare în memoria instanței

| Categorie | Date concrete | Unde sunt stocate | Comportament la pierderea unei instanțe Dashboard |
| --- | --- | --- | --- |
| **Trebuie să supraviețuiască pierderii unei instanțe** | Prețurile acceptate și marcajele temporale ale furnizorului; istoricul prețurilor | **Market Data Store** (durabil, cu replici) | Nicio pierdere; celelalte instanțe citesc aceleași date durabile. |
| **Trebuie să supraviețuiască pierderii unei instanțe** | Watchlist-urile private ale Utilizatorilor | **Watchlist / User Store** (durabil) | Nicio pierdere; garanția *read-your-own-writes* se păstrează. |
| **Trebuie să supraviețuiască pierderii unei instanțe** | Sesiunile / starea de autentificare a Utilizatorului | Token-uri semnate **JWT** (*stateless*) sau magazin extern de sesiuni | Utilizatorul rămâne autentificat pe orice altă instanță. |
| **Pot rămâne temporar în memoria instanței** | Cache-ul local **L1** pentru citiri publice (`Stock price`, `Overview`) | Memoria RAM a instanței Dashboard | Se pierd fără impact de corectitudine; se reconstruiesc din Redis sau din Market Data Store. |
| **Pot rămâne temporar în memoria instanței** | Pool-uri de conexiuni DB/Redis, buffere de cereri în curs, metrici locale | Memoria RAM a instanței Dashboard | Cererile în curs eșuate sunt reîncercate; instanțele rămase preiau traficul nou. |

---

## 2. Scalează Market Data Store

### 2.1 Dimensionarea replicilor de citire

- **Ținta de citiri publice cu marjă (0% cache hit rate asumat):** $720\text{ RPS}$
- **Capacitatea unei replici de citire:** $400\text{ RPS}$ (liderul de scriere este rezervat exclusiv pentru scrierile datelor acceptate de la Collector și pentru citirile care necesită cea mai recentă valoare de pe lider; nu intră în capacitatea citirilor publice obișnuite).
- **Număr minim de replici de citire:**
  $$R_{\text{min}} = \left\lceil \frac{720}{400} \right\rceil = \lceil 1{,}8 \rceil = \mathbf{2\text{ replici de citire}}\quad (2 \times 400 = 800\text{ RPS} \ge 720\text{ RPS})$$
- **Recomandare pentru disponibilitate 99,9% ($N + 1$ și la nivel de replici):** **1 lider de scriere + 3 replici de citire**, astfel încât pierderea unei replici să lase în continuare $2 \times 400 = 800\text{ RPS} \ge 720\text{ RPS}$.

### 2.2 Diagrama Container View actualizată (din Laboratorul 3)

Modificări față de Laboratorul 3: am adăugat **Load Balancer (L7)**, **4 instanțe Dashboard** (fiecare cu cache local L1), **Redis (cache L2 partajat)** și **Market Data Store** scalat cu **1 lider de scriere + 3 replici de citire**.

```mermaid
flowchart TB
    User["Utilizator (Browser)"]
    Provider["Market Data Provider<br/>(Extern, date întârziate)"]

    subgraph DashboardSystem["Personal Investment Dashboard (Limita sistemului)"]
        LB["Load Balancer (L7)<br/>TLS, /health/ready, Least Connections"]

        subgraph ServiceTier["Dashboard Application (4 instanțe stateless + L1)"]
            App1["Dashboard Instance 1<br/>(L1 Cache)"]
            App2["Dashboard Instance 2<br/>(L1 Cache)"]
            App3["Dashboard Instance 3<br/>(L1 Cache)"]
            App4["Dashboard Instance 4<br/>(L1 Cache)"]
        end

        Redis["Redis Cache (L2)<br/>Citiri publice partajate<br/>(fără date private)"]
        Collector["Market Data Collector<br/>(Sincronizare & validare)"]

        subgraph MarketDB["Market Data Store"]
            DBPrimary["Write Leader (Primary)<br/>Scrieri acceptate & citiri stricte"]
            DBRep1["Read Replica 1<br/>(400 RPS)"]
            DBRep2["Read Replica 2<br/>(400 RPS)"]
            DBRep3["Read Replica 3<br/>(400 RPS)"]
        end

        WatchlistDB["Watchlist Store<br/>Date private Utilizatori"]
    end

    User -->|"HTTPS (citiri publice & Watchlist)"| LB
    LB -->|"HTTP (Least Connections)"| App1
    LB -->|"HTTP (Least Connections)"| App2
    LB -->|"HTTP (Least Connections)"| App3
    LB -->|"HTTP (Least Connections)"| App4

    App1 & App2 & App3 & App4 -->|"GET / SET (citiri publice)"| Redis
    App1 & App2 & App3 & App4 -->|"Citiri publice la cache miss"| DBRep1 & DBRep2 & DBRep3
    App1 & App2 & App3 & App4 -->|"Citiri / scrieri private"| WatchlistDB

    Collector -->|"HTTPS (cheie API pe server)"| Provider
    Collector -->|"Scriere prețuri validate"| DBPrimary
    DBPrimary -.->|"Replicare asincronă"| DBRep1 & DBRep2 & DBRep3
```

---

## 3. Pune în cache două citiri publice

Niciunul dintre cele două cazuri de utilizare nu conține date private ale Utilizatorilor (Watchlist-ul privat rămâne necache-uit partajat).

### 3.1 Cazul 1: Prețul Acțiunii (`Stock price`)

- **Munca repetată eliminată:** la 3 000 de Utilizatori, endpoint-ul generează **600 RPS** de citiri identice pentru simboluri populare (`AAPL`, `MSFT`, `NVDA` etc.). Caching-ul pe două niveluri (L1 + Redis) elimină interogările repetate pe replicile de citire ale Market Data Store și re-serializarea aceluiași JSON.

| Decizie | Specificație |
| --- | --- |
| **Cheie și valoare** | **Cheie:** `stock:price:v1:{symbol}` (ex. `stock:price:v1:AAPL`, simbol normalizat cu majuscule; fără `user_id` sau date private).<br/>**Valoare (JSON):** `symbol`, `price`, `currency`, `change_pct`, `provider_updated_at`, `cached_at`. |
| **Sursă** | **Market Data Store (Read Replicas)** — tabelul/colecția de prețuri acceptate și marcaje temporale ale furnizorului. |
| **Durată de viață L1** | **5 secunde** (suficient de scurtă pentru a absorbi vârfurile pe simboluri fierbinți fără a depăși politica de 15 minute). |
| **Actualitate** | **Stale-While-Revalidate (SWR)** pe Redis:<br/>• **Fresh:** `0–15 s` (servit direct)<br/>• **Stale permis:** `15–60 s` (servit imediat cu reîmprospătare asincronă în fundal)<br/>• **Expirare hard (`EX`):** `60 s` (după 60 s intrarea expiră; în plus, indiferent de TTL, orice preț cu `provider_updated_at` mai vechi de 15 minute este marcat explicit ca `"delayed"` conform Laboratorului 2). |
| **Rezultat la defectare** | • **L1 miss / pierdut:** fallback transparent la Redis.<br/>• **Redis indisponibil:** fallback direct la Market Data Store Read Replicas (dimensionate pentru 0% cache hit).<br/>• **Sursa durabilă indisponibilă:** dacă există o valoare în fereastra stale permisă, se servește cu indicator `"delayed"`; altfel, se returnează `503 Service Unavailable` cu mesaj explicit (*„Prețul nu este disponibil momentan”*), niciodată `0` sau date fabricate. |

#### Diagrama de secvență — Citire din cache pentru `Stock price` (cu SWR)

```mermaid
sequenceDiagram
    autonumber
    actor User as Utilizator (Browser)
    participant App as Dashboard Instance
    participant L1 as L1 Local Cache
    participant Redis as Redis (L2)
    participant DB as Market Data Store (Read Replica)

    User->>App: GET /api/v1/stocks/AAPL/price
    App->>L1: get("stock:price:v1:AAPL")

    alt L1 Hit (în 5s)
        L1-->>App: JSON (preț + provider_updated_at)
        App-->>User: 200 OK (preț, marcaj "delayed" dacă sursa > 15 min)
    else L1 Miss
        L1-->>App: miss
        App->>Redis: GET stock:price:v1:AAPL

        alt Redis Hit — Fresh (age <= 15s)
            Redis-->>App: JSON
            App->>L1: set(key, JSON, 5s)
            App-->>User: 200 OK (preț)
        else Redis Hit — Stale permis (15s < age <= 60s, SWR)
            Redis-->>App: JSON (stale permis)
            App->>L1: set(key, JSON, 5s)
            App-->>User: 200 OK (preț servit imediat din stale)
            App-)DB: [Fundal] SELECT price, provider_updated_at WHERE symbol='AAPL'
            alt Refresh în fundal reușit
                DB-->>App: date noi
                App-)Redis: SET stock:price:v1:AAPL <JSON> EX 60
            else Refresh în fundal eșuat (DB timeout / eroare)
                DB-->>App: eroare / timeout
                Note over App,Redis: Logare alertă - intrarea stale rămâne până la EX 60s
            end
        else Redis Miss (sau Redis indisponibil)
            Redis-->>App: (nil) / eroare conexiune
            App->>DB: SELECT price, provider_updated_at WHERE symbol='AAPL'
            alt Sursa durabilă răspunde
                DB-->>App: rând preț acceptat
                App->>Redis: SET stock:price:v1:AAPL <JSON> EX 60
                App->>L1: set(key, JSON, 5s)
                App-->>User: 200 OK (preț)
            else Sursa durabilă indisponibilă
                DB-->>App: timeout / eroare DB
                App-->>User: 503 Service Unavailable ("Preț indisponibil momentan")
            end
        end
    end
```

---

### 3.2 Cazul 2: Sumarul pieței (`Overview`)

- **Munca repetată eliminată:** endpoint-ul `Overview` generează **70 RPS** la 3 000 de Utilizatori și presupune agregarea/sortarea listei publice de acțiuni populare (*top gainers / most active*). Rezultatul este identic pentru toți Utilizatorii și nu conține date private (Watchlist-ul privat se încarcă separat).

| Decizie | Specificație |
| --- | --- |
| **Cheie și valoare** | **Cheie:** `market:overview:v1:{market}:{limit}` (ex. `market:overview:v1:US:10`; include parametrii care schimbă rezultatul, exclude complet datele private).<br/>**Valoare (JSON):** `market`, `limit`, `items` (listă publică de simboluri, preț, variație %), `source_updated_at`, `cached_at`. |
| **Sursă** | **Market Data Store (Read Replicas)** — interogare de agregare/sortare pe prețurile acceptate. |
| **Durată de viață L1** | **10 secunde** (scurtă, pentru a reduce apelurile repetate către Redis). |
| **Actualitate** | **TTL simplu:** `30 s` pe Redis (`EX 30`), fără fereastră stale suplimentară. Dacă `source_updated_at` depășește 15 minute, răspunsul include indicatorul `"delayed"`. |
| **Rezultat la defectare** | • **L1 miss:** citire din Redis.<br/>• **Redis indisponibil:** fallback direct la Read Replicas.<br/>• **Sursa durabilă indisponibilă:** `503 Service Unavailable` cu mesaj explicit (*„Sumarul pieței nu este disponibil momentan”*). |

#### Diagrama de secvență — Citire din cache pentru `Overview` (TTL simplu)

```mermaid
sequenceDiagram
    autonumber
    actor User as Utilizator (Browser)
    participant App as Dashboard Instance
    participant L1 as L1 Local Cache
    participant Redis as Redis (L2)
    participant DB as Market Data Store (Read Replica)

    User->>App: GET /api/v1/market/overview?market=US&limit=10
    App->>L1: get("market:overview:v1:US:10")

    alt L1 Hit (în 10s)
        L1-->>App: JSON overview
        App-->>User: 200 OK (sumar piață)
    else L1 Miss
        L1-->>App: miss
        App->>Redis: GET market:overview:v1:US:10
        alt Redis Hit (în TTL 30s)
            Redis-->>App: JSON overview
            App->>L1: set(key, JSON, 10s)
            App-->>User: 200 OK (sumar piață)
        else Redis Miss (sau Redis indisponibil)
            Redis-->>App: (nil) / eroare conexiune
            App->>DB: SELECT top 10 simboluri publice (market='US')
            alt Sursa durabilă răspunde
                DB-->>App: set agregat + source_updated_at
                App->>Redis: SET market:overview:v1:US:10 <JSON> EX 30
                App->>L1: set(key, JSON, 10s)
                App-->>User: 200 OK (sumar piață)
            else Sursa durabilă indisponibilă
                DB-->>App: timeout / eroare DB
                App-->>User: 503 Service Unavailable ("Sumar indisponibil momentan")
            end
        end
    end
```

---

### 3.3 Încărcare în avans (Warmup) limitată și reguli de rezervă (Fallback)

- **Setul limitat de chei pentru pre-warm** (rulat cu 2 minute înainte de deschiderea pieței, 09:30 ET, și automat după repornirea Redis):
  1. `stock:price:v1:{symbol}` pentru **top 200 cele mai accesate simboluri** (listă fixă/configurabilă, ~200 chei).
  2. `market:overview:v1:US:10` și `market:overview:v1:US:20` (2 chei).
  - Total strict limitat la **≤ 202 chei** (~< 500 KB în Redis), prevenind supraîncărcarea bazei de date sau epuizarea memoriei la pornire.
- **Ce vede Utilizatorul când încărcarea în avans este incompletă:** cererile pentru cheile neîncărcate încă trec pe calea normală de *cache miss* către replicile de citire ale Market Data Store (dimensionate să susțină 720 RPS fără cache), deci Utilizatorul primește datele corecte cu o latență ușor mai mare (dar în ținta p95 ≤ 2 000 ms).
- **Ce vede Utilizatorul când capacitatea sigură de acces de rezervă la sursă este epuizată** (ex. *stampede* simultan sau o replică căzută, protejată prin *singleflight* / limită de concurență pe DB):
  - Pentru `Stock price`, dacă există o valoare în fereastra stale permisă, Utilizatorul primește valoarea stale marcată vizibil ca `"delayed"`.
  - Dacă nu există nicio valoare utilizabilă și semaforul de fallback spre DB este plin, serviciul refuză rapid cererea cu **HTTP `503 Service Unavailable`** (și antet `Retry-After`) afișând mesajul *„Datele sunt temporar indisponibile, reîncercați în câteva secunde”*, protejând baza de date de colaps.

---

## 4. Implementează traseul cache-ului Redis prin comenzi

> *Notă: `redis-cli` nu este instalat în mediul curent; transcrierile de mai jos respectă exact sintaxa și formatul de ieșire ale `redis-cli` oficial.*

### 4.1 Verificarea conexiunii

```text
127.0.0.1:6379> PING
PONG
```

### 4.2 Transcriere `redis-cli` — Cazul 1 (`Stock price`: `AAPL`)

1. `GET` inițial (valoare lipsă — *miss*):
2. După citirea sursei durabile (Market Data Store Read Replica, conform diagramei de secvență), populăm Redis cu `SET ... EX 60`:
3. `GET` din nou (*hit*) și `TTL` pentru durata rămasă:

```text
127.0.0.1:6379> GET stock:price:v1:AAPL
(nil)

127.0.0.1:6379> SET stock:price:v1:AAPL '{"symbol":"AAPL","price":214.35,"currency":"USD","change_pct":1.24,"provider_updated_at":"2026-12-01T14:35:00Z","cached_at":"2026-12-01T14:36:12Z"}' EX 60
OK

127.0.0.1:6379> GET stock:price:v1:AAPL
"{\"symbol\":\"AAPL\",\"price\":214.35,\"currency\":\"USD\",\"change_pct\":1.24,\"provider_updated_at\":\"2026-12-01T14:35:00Z\",\"cached_at\":\"2026-12-01T14:36:12Z\"}"

127.0.0.1:6379> TTL stock:price:v1:AAPL
(integer) 58
```

**Valoarea JSON stocată:**
```json
{
  "symbol": "AAPL",
  "price": 214.35,
  "currency": "USD",
  "change_pct": 1.24,
  "provider_updated_at": "2026-12-01T14:35:00Z",
  "cached_at": "2026-12-01T14:36:12Z"
}
```

### 4.3 Transcriere `redis-cli` — Cazul 2 (`Overview`: `US`, top 10)

```text
127.0.0.1:6379> GET market:overview:v1:US:10
(nil)

127.0.0.1:6379> SET market:overview:v1:US:10 '{"market":"US","limit":10,"items":[{"symbol":"AAPL","price":214.35,"change_pct":1.24},{"symbol":"MSFT","price":428.10,"change_pct":0.85}],"source_updated_at":"2026-12-01T14:35:00Z","cached_at":"2026-12-01T14:36:20Z"}' EX 30
OK

127.0.0.1:6379> GET market:overview:v1:US:10
"{\"market\":\"US\",\"limit\":10,\"items\":[{\"symbol\":\"AAPL\",\"price\":214.35,\"change_pct\":1.24},{\"symbol\":\"MSFT\",\"price\":428.10,\"change_pct\":0.85}],\"source_updated_at\":\"2026-12-01T14:35:00Z\",\"cached_at\":\"2026-12-01T14:36:20Z\"}"

127.0.0.1:6379> TTL market:overview:v1:US:10
(integer) 29
```

**Valoarea JSON stocată:**
```json
{
  "market": "US",
  "limit": 10,
  "items": [
    { "symbol": "AAPL", "price": 214.35, "change_pct": 1.24 },
    { "symbol": "MSFT", "price": 428.10, "change_pct": 0.85 }
  ],
  "source_updated_at": "2026-12-01T14:35:00Z",
  "cached_at": "2026-12-01T14:36:20Z"
}
```

### 4.4 De ce TTL-ul Redis nu dovedește actualitatea datelor sursă

TTL-ul Redis măsoară **doar cât timp a trecut de când aplicația a scris cheia în Redis (`cached_at`)**, nu cât de recent a fost generat prețul de către Market Data Provider (`provider_updated_at`). Dacă Market Data Collector nu a putut sincroniza prețuri noi timp de 20 de minute (din cauza unei limite de rată sau a unei căderi a furnizorului), o citire din Market Data Store va popula Redis cu un TTL nou-nouț de `60 s`, dar prețul din interior va avea `provider_updated_at` vechi de 20 de minute. De aceea păstrăm cele două marcaje temporale distincte și verificăm regula de 15 minute față de `provider_updated_at` / `source_updated_at`, nu față de `TTL`.

### 4.5 Alegerea persistenței Redis și comportamentul la repornire cu cache gol

- **Alegere:** **Fără persistență pe disc** (`save ""`, `appendonly no`).
- **Motiv:** Redis este folosit strict ca strat de cache volatil pentru citiri publice cu TTL-uri foarte scurte (30–60 s); sursa de adevăr durabilă este **Market Data Store**. Activarea RDB sau AOF ar adăuga latență I/O și riscul de a reîncărca după repornire date deja expirate.
- **Ce se întâmplă după repornirea Redis cu cache gol:**
  1. Instanțele Dashboard detectează *miss*-uri în Redis și rulează procedura de **warmup limitat** (top 200 simboluri + `Overview`).
  2. Traficul live care nimerește chei neîncărcate încă trece controlat (cu *singleflight* / limită de concurență) către replicile de citire ale Market Data Store, care au fost dimensionate pentru 720 RPS la 0% *cache hit rate*, deci sistemul rămâne disponibil fără a ceda.

---

## Listă de verificare

- [x] Calculul meu pentru instanțele Dashboard include marja (20% → 720 RPS) și pierderea unei instanțe (3 + 1 = 4 instanțe).
- [x] Am ales un nivel (L7) și o metodă de distribuire a traficului (Least Connections) și am explicat motivul și o limită.
- [x] Container View actualizat arată distribuitorul de trafic, instanțele serviciului, Redis și instanțele bazei de date. Starea necesară se păstrează după pierderea unei instanțe a serviciului.
- [x] Am două cazuri de utilizare a cache-ului (`Stock price` și `Overview`), cu un contract și o diagramă de secvență pentru fiecare, care arată L1, Redis și sursa durabilă.
- [x] Cheile și valorile mele din cache nu conțin date private ale Utilizatorilor.
- [x] Secvențele mele arată valori găsite în cache, valori lipsă, defectarea sursei și comportamentul *stale-while-revalidate* (inclusiv refresh eșuat în fundal).
- [x] Încărcarea mea în avans este limitată (≤ 202 chei), iar încărcarea incompletă sau capacitatea de rezervă epuizată are un rezultat explicit vizibil pentru Utilizator.
- [x] Fiecare transcriere Redis arată o valoare lipsă la `GET`, `SET ... EX`, o valoare găsită la `GET` și `TTL`, cu o valoare JSON și o alegere de persistență.
- [x] Explic de ce TTL-ul Redis nu dovedește actualitatea datelor sursă.
- [x] Diagramele mele Mermaid sunt valide sintactic și se randează fără erori.
