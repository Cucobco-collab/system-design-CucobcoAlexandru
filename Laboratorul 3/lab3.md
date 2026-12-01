# Laboratorul 3: Desenează limita Dashboard-ului

---

## Context și date de pornire

Această arhitectură de bază pornește de la contractul produsului din **Laboratorul 1** și de la țintele cantitative din **Laboratorul 2**:

- **Utilizator autentificat** — actorul uman direct care răsfoiește și filtrează Stocks, citește prețuri și istoric și își administrează un Watchlist privat.
- **Market Data Provider** — sistemul extern care furnizează date de piață întârziate (~15 minute) și poate returna date invalide, poate limita cererile (`429`) sau poate fi indisponibil.
- **Ținte de calitate și volum de lucru (din Laboratorul 2):**
  - Latență citiri: **p95 ≤ 2.000 ms** la limita serverului (timeout HTTP `504` la 2.000 ms).
  - Prospețime prețuri: întârziere maximă acceptată **15 minute** față de timestamp-ul furnizorului; datele mai vechi sunt marcate vizibil ca întârziate/indisponibile; un preț lipsă este afișat ca **indisponibil**, niciodată `0`.
  - Consistență Watchlist: garanție **read-your-own-writes** în aceeași sesiune și izolare strictă între utilizatori.
  - Scară țintă: **300 / 3.000 / 30.000** utilizatori concurenți (trafic stabil și vârf la deschiderea pieței), cu **decuplare completă** între citirile utilizatorilor și cererile către furnizor.

---

## 1. Diagrama System Context

Diagrama delimitează sistemul **Personal Investment Dashboard** ca o cutie neagră, evidențiind exclusiv actorul uman direct, sistemul extern conectat direct și scopul fiecărei relații. Nu sunt incluse componente interne de execuție sau tehnologii.

```mermaid
flowchart LR
    User["Utilizator autentificat\n(Actor uman direct)"]
    Dashboard["Personal Investment Dashboard\n(Sistemul proiectat)\nOferă vizualizare piață, filtrare, căutare,\nprețuri, istoric și Watchlist privat"]
    Provider["Market Data Provider\n(Sistem extern)\nFurnizează referințe Stock, prețuri\nîntârziate și date istorice"]

    User -->|"Răsfoiește, filtrează, caută Stocks,\ncitește prețuri/istoric și modifică\nWatchlist-ul privat (HTTPS)"| Dashboard
    Dashboard -->|"Sincronizează periodic datele de piață\nfolosind credențiale pe server (HTTPS)"| Provider
```

---

## 2. Diagrama Container

Deschidem limita sistemului **Personal Investment Dashboard** în cel mai mic set de unități de execuție și stocări de date capabil să îndeplinească cerințele funcționale și de calitate:

| Container | Responsabilitate principală |
| :--- | :--- |
| **Web Application (Browser SPA)** | Afișează interfața pentru Overview, Filter, Search, Stock detail, History și Watchlist; trimite cereri autentificate către backend fără a deține credențiale de furnizor. |
| **Dashboard Application** | Serviciul API principal; autentifică și autorizează cererile, validează intrările, servește toate citirile exclusiv din stocarea internă și aplică modificările Watchlist-ului privat. |
| **Market Data Collector** | Proces de fundal (worker planificat) care preia periodic datele de la Market Data Provider folosind credențiale stocate exclusiv pe server, le validează și le scrie în stocarea internă. |
| **Dashboard Database** | Stocare internă durabilă pentru datele de piață sincronizate (referințe Stock, ultimele prețuri cu timestamp-ul furnizorului, istoric) și Watchlist-urile private ale utilizatorilor. |

```mermaid
flowchart TB
    User["Utilizator autentificat"]
    Provider["Market Data Provider\n(Sistem extern)"]

    subgraph Dashboard["Personal Investment Dashboard"]
        WebApp["Web Application\n(Browser SPA)\nInterfață utilizator pentru citiri\nși administrare Watchlist"]
        App["Dashboard Application\n(Serviciu API)\nAutentificare, autorizare, validare,\ncitiri piață și gestiune Watchlist"]
        Collector["Market Data Collector\n(Worker de fundal)\nSincronizare periodică și validare\ndate de piață"]
        DB[("Dashboard Database\n(Stocare internă)\nReferințe Stock, prețuri, istoric\nși Watchlist-uri private")]
    end

    User -->|"Interacționează în browser (HTTPS)"| WebApp
    WebApp -->|"Cereri API citire / modificare\nWatchlist (HTTPS/JSON)"| App
    App -->|"Citește date piață și\ncitește/scrie Watchlist-uri (SQL)"| DB
    Collector -->|"Preluare periodică date piață\ncu credențiale pe server (HTTPS)"| Provider
    Collector -->|"Scrie datele de piață validate (SQL)"| DB
```

---

## 3. Diagrama Component (Dashboard Application)

Această diagramă deschide **exclusiv containerul `Dashboard Application`** din diagrama Container, arătând componentele sale logice principale, responsabilitățile fiecăreia și containerele cu care comunică direct.

| Componentă | Responsabilitate |
| :--- | :--- |
| **Auth & Access Guard** | Verifică identitatea sesiunii/token-ului și impune regulile de autorizare (proprietatea asupra Watchlist-ului privat). |
| **Request Validator** | Validează formatul și limitele datelor de intrare (simbol Stock, filtre, termeni de căutare, payload Watchlist) și respinge cererile invalide. |
| **Market Read Service** | Execută fluxurile de citire (Overview, Filter, Search, Stock price, History), verifică prospețimea prețului față de pragul de 15 minute și tratează lipsa datelor ca `unavailable`. |
| **Watchlist Service** | Gestionează citirea și modificarea Watchlist-ului privat al utilizatorului autentificat, garantând izolarea datelor și consistența read-your-own-writes. |
| **Data Access Layer** | Execută interogările și tranzacțiile către `Dashboard Database`, gestionând timeout-urile și mapând erorile de stocare în răspunsuri controlate. |

```mermaid
flowchart TB
    WebApp["Web Application\n(Container extern)"]
    DB[("Dashboard Database\n(Container extern)")]

    subgraph DashboardApp["Dashboard Application (Container)"]
        Auth["Auth & Access Guard\nVerificare identitate sesiune\nși permisiuni proprietate"]
        Validator["Request Validator\nValidare simboluri, filtre\nși payload-uri"]
        MarketRead["Market Read Service\nCitiri piață, verificare prospețime\nși marcare date lipsă/învechite"]
        Watchlist["Watchlist Service\nCitire și modificare Watchlist\nprivat (read-your-own-writes)"]
        DAL["Data Access Layer\nAcces tranzacțional și interogări\ncătre stocarea internă"]
    end

    WebApp -->|"Cereri API autentificate (HTTPS)"| Auth
    Auth -->|"Cereri autentificate"| Validator
    Validator -->|"Cereri valide de citire piață"| MarketRead
    Validator -->|"Cereri valide de Watchlist"| Watchlist
    Auth -->|"Verificare proprietate Watchlist"| Watchlist
    MarketRead -->|"Citește referințe, prețuri, istoric"| DAL
    Watchlist -->|"Citește / scrie Watchlist privat"| DAL
    DAL -->|"Interogări și tranzacții (SQL)"| DB
```

---

## 4. Diagrame de secvență

Toate diagramele folosesc participanți consecvenți cu diagramele Container și Component și acoperă rezultatele normale, acțiunile respinse și cazurile de defectare prin blocuri `alt`.

---

### A. Sincronizează datele de piață

```mermaid
sequenceDiagram
    participant Timer as Scheduler Intern
    participant Collector as Market Data Collector
    participant Provider as Market Data Provider
    participant DB as Dashboard Database

    Timer->>Collector: Declanșează sincronizarea periodică (ex. la 1 min)
    Note over Collector: Încarcă cheia API a furnizorului<br/>exclusiv din configurația serverului
    Collector->>Provider: Cerere HTTPS prețuri și referințe (cu API Key pe server)

    alt Răspuns valid de la furnizor (HTTP 200)
        Provider-->>Collector: Payload cu simboluri, prețuri și provider_timestamp
        Collector->>Collector: Validează schema, preț > 0 și timestamp valid

        alt Datele trec validarea
            Collector->>DB: Tranzacție upsert prețuri curente și istoric
            DB-->>Collector: Commit confirmat
            Note over DB: Datele acceptate devin imediat disponibile<br/>pentru citirile ulterioare ale Dashboard Application
        else Date invalide (preț negativ, lipsă sau timestamp corupt)
            Collector->>Collector: Respinge datele invalide și înregistrează alerta
            Note over DB: Datele acceptate anterior rămân intacte,<br/>nu se suprascriu cu valori invalide
        end

    else Timeout la furnizor sau limitare cereri (429 / 5xx)
        Provider-->>Collector: Eroare 429 Rate Limit / Timeout / 5xx
        Collector->>Collector: Oprește ciclul curent, aplică backoff și loghează incidentul
        Note over DB: Datele acceptate anterior rămân intacte,<br/>la depășirea pragului de 15 min vor fi marcate<br/>ca întârziate sau indisponibile la citire
    end
```

**Ipoteze inițiale (Flux A):**
1. Sincronizarea este declanșată exclusiv de un programator intern (`Scheduler Intern`) al `Market Data Collector`, niciodată direct de o cerere a unui utilizator.
2. Credențialele de acces către `Market Data Provider` sunt stocate și utilizate exclusiv pe server, în `Market Data Collector`.
3. `Dashboard Database` conține deja ultimul set de date acceptate anterior (dacă a existat cel puțin o sincronizare reușită).
4. Orice eșec de sincronizare (date invalide, timeout sau `429`) lasă nemodificate datele acceptate anterior; starea de prospețime este evaluată ulterior pe baza `provider_timestamp`.

---

### B. Citește prețul unui Stock

> **Decuplare față de furnizor:** O citire a Utilizatorului **nu necesită și nu declanșează niciodată o cerere nouă către `Market Data Provider`**. Toate citirile sunt servite exclusiv din datele sincronizate anterior în `Dashboard Database`.

```mermaid
sequenceDiagram
    participant User as Utilizator autentificat
    participant WebApp as Web Application
    participant Auth as Auth & Access Guard
    participant Val as Request Validator
    participant Read as Market Read Service
    participant DAL as Data Access Layer
    participant DB as Dashboard Database

    User->>WebApp: Selectează un Stock pentru afișarea prețului
    WebApp->>Auth: GET /stocks/{symbol}/price (cu token de sesiune)

    alt Sesiune invalidă sau expirată
        Auth-->>WebApp: 401 Unauthorized
        WebApp-->>User: Solicită reautentificarea
    else Sesiune validă
        Auth->>Val: Transmite cererea cu identitatea utilizatorului

        alt Simbol Stock invalid sau malformat
            Val-->>WebApp: 400 Bad Request
            WebApp-->>User: Afișează mesaj de eroare pentru simbol invalid
        else Intrare validă
            Val->>Read: Solicită prețul pentru {symbol}
            Read->>DAL: Citește ultimul preț și provider_timestamp
            DAL->>DB: SELECT price, provider_timestamp WHERE symbol = ?

            alt Defectare a stocării (eroare conexiune / timeout DB)
                DB-->>DAL: Eroare / Timeout stocare
                DAL-->>Read: StorageError
                Read-->>WebApp: 503 Service Unavailable (sau 504 la limita de 2.000 ms)
                WebApp-->>User: Afișează mesaj că datele sunt temporar indisponibile
            else Interogare reușită
                DB-->>DAL: Rezultat interogare
                DAL-->>Read: Înregistrare preț (sau absentă)

                alt Preț lipsă (fără date sincronizate)
                    Read-->>WebApp: 200 OK (status: unavailable, price: null)
                    WebApp-->>User: Afișează "Preț indisponibil" (niciodată 0)
                else Date mai vechi decât limita acceptată (> 15 min)
                    Read-->>WebApp: 200 OK (status: delayed/stale, price, provider_timestamp)
                    WebApp-->>User: Afișează prețul cu indicator vizibil "Întârziat" și ora furnizorului
                else Preț valid și în limita de prospețime (<= 15 min)
                    Read-->>WebApp: 200 OK (status: ok, price, provider_timestamp)
                    WebApp-->>User: Afișează prețul curent și ora furnizorului
                end
            end
        end
    end
```

**Ipoteze inițiale (Flux B):**
1. Utilizatorul are o sesiune activă (sau un token de sesiune ce trebuie verificat de `Auth & Access Guard`).
2. Pragul maxim de prospețime acceptat este **15 minute** raportat la `provider_timestamp` (conform Laboratorului 2).
3. `Market Data Provider` nu este implicat în calea de citire; întârzierea sau indisponibilitatea furnizorului se reflectă prin vechimea sau lipsa datelor din `Dashboard Database`.
4. Un răspuns rapid de tip `unavailable` poate respecta ținta de latență (p95 ≤ 2.000 ms), dar este contabilizat separat față de citirile cu date corecte.

---

### C. Modifică un Watchlist privat

```mermaid
sequenceDiagram
    participant User as Utilizator autentificat
    participant WebApp as Web Application
    participant Auth as Auth & Access Guard
    participant Val as Request Validator
    participant WL as Watchlist Service
    participant DAL as Data Access Layer
    participant DB as Dashboard Database

    User->>WebApp: Adaugă sau elimină un Stock din Watchlist
    WebApp->>Auth: POST/DELETE /watchlists/{watchlistId}/items (cu token)

    alt Sesiune invalidă sau expirată
        Auth-->>WebApp: 401 Unauthorized
        WebApp-->>User: Solicită reautentificarea
    else Sesiune validă
        Auth->>Val: Transmite cererea + userId autentificat

        alt Date de intrare invalide (simbol lipsă / format greșit)
            Val-->>WebApp: 400 Bad Request
            WebApp-->>User: Afișează eroare de validare
        else Intrare validă
            Val->>WL: Solicită modificarea Watchlist-ului pentru userId
            WL->>DAL: Verifică proprietarul {watchlistId}
            DAL->>DB: SELECT owner_user_id FROM watchlists WHERE id = ?
            DB-->>DAL: owner_user_id
            DAL-->>WL: owner_user_id

            alt Încercare neautorizată (owner_user_id != userId)
                WL-->>WebApp: 403 Forbidden
                WebApp-->>User: Respinge acțiunea (acces interzis) - Watchlist nemodificat
            else Permisiune confirmată (proprietar valid)
                WL->>DAL: Aplică modificarea în Watchlist
                DAL->>DB: Tranzacție INSERT/DELETE item în Watchlist

                alt Defectare a stocării (eroare / timeout DB)
                    DB-->>DAL: Eroare / Rollback tranzacție
                    DAL-->>WL: StorageError
                    WL-->>WebApp: 503 Service Unavailable
                    WebApp-->>User: Raportează eșecul salvării - nicio modificare confirmată
                else Scriere confirmată durabil în DB
                    DB-->>DAL: Commit confirmat
                    DAL-->>WL: Succes persistat
                    Note over WL,WebApp: Punctul de raportare a succesului:<br/>abia după confirmarea commit-ului în DB
                    WL-->>WebApp: 200 OK / 201 Created (starea actualizată)
                    WebApp-->>User: Confirmă modificarea în Watchlist
                    Note over User,DB: Următoarea citire a Watchlist-ului de către același<br/>Utilizator trebuie să reflecte imediat această modificare
                end
            end
        end
    end
```

**Ipoteze inițiale (Flux C):**
1. Fiecare Watchlist aparține unui singur `owner_user_id`; un utilizator nu poate citi sau modifica Watchlist-ul altui utilizator.
2. Verificările de identitate (`401`), validare intrare (`400`) și permisiune de proprietate (`403`) au loc strict înainte de orice scriere în `Dashboard Database`.
3. Succesul (`200 OK` / `201 Created`) este raportat clientului **exclusiv după confirmarea durabilă (commit) a tranzacției** în `Dashboard Database`.
4. După confirmarea succesului, următoarea citire a Watchlist-ului din aceeași sesiune a aceluiași Utilizator trebuie să reflecte imediat modificarea (garanția *read-your-own-writes*).

---

## Listă de verificare

- [x] Am inclus o diagramă System Context, una Container și una Component.
- [x] Am inclus cele trei diagrame de secvență cerute.
- [x] Toate cele șase blocuri Mermaid se afișează fără erori.
- [x] Diagrama Component deschide numai Dashboard Application.
- [x] Fluxurile mele arată rezultate normale, acțiuni respinse și rezultate în caz de defectare.
- [x] Proiectarea acoperă citirile normale, datele private, preluarea datelor de la furnizor și defectările.
