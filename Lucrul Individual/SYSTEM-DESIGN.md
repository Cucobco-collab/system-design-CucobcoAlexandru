# System Design: bucuriasind.com

**Status:** În producție (iterația v19 — lansat oficial pe 3 martie 2025)  
**Domeniu:** Platforma web și sistemul de rezervări sejururi & tratamente — Stațiunea Balneară „Bucuria-Sind” (Vadul lui Vodă, Moldova)

---

## 1. Problema, scopul și non-scopurile

### Promisiunea produsului
**`bucuriasind.com`** permite oaspeților Stațiunii Balneare „Bucuria-Sind” să consulte online camerele și pachetele de tratament balnear, să verifice disponibilitatea în timp real și să rezerve sejurul fără apeluri telefonice și fără risc de suprarezervare (*double-booking*).

### Actori
- **Oaspete / Pacient:** Caută camere (1-loc, 2-locuri, Lux) și pachete medicale (profil cardiovascular, locomotor, nervos, digestiv, urinar, endocrin), verifică disponibilitatea, plătește avansul și își vede rezervările.
- **Recepție / Admin Stațiune Balneară:** Gestionează camerele, tarifele sezoniere, cotele de proceduri (balneoterapie, fizioterapie, kinetoterapie, ozonoterapie, apă minerală proprie) și rezervările la ghișeu.
- **Sisteme externe:** Procesator de Plăți (card + webhook) și Serviciu Email/SMS (confirmări și vouchere).

### Scopuri (*Goals*)
1. Consultarea catalogului de camere și a pachetelor de tratament.
2. Verificarea disponibilității pe interval de date și blocarea temporară a camerei (15 minute) pe durata plății.
3. Confirmarea online a rezervării și trimiterea voucherului pe email/SMS.
4. Inventar unic pentru rezervările online și cele făcute de recepție.

### Non-scopuri (*Non-Goals* pentru iterația curentă — v19)
1. Fără dosar medical electronic complet (EMR) și fără diagnostic/telemedicină.
2. Fără decontare automată directă cu CNAS sau sindicate (biletele subvenționate se introduc manual de recepție).
3. Fără modul intern de contabilitate sau facturare ERP.

### Constrângeri principale
- **Zero *double-booking*:** Nu pot exista două rezervări confirmate pe aceeași cameră în nopți care se suprapun.
- **Sezonalitate:** Traficul crește de $5\times$ în sezonul estival (mai–septembrie).
- **Securitate plăți:** Datele cardurilor sunt procesate exclusiv de Procesatorul de Plăți (nu ating serverele noastre).

---

## 2. Cerințe funcționale (RFC 2119)

### `MUST`
- **FR-1:** Sistemul `MUST` afișa tipurile de camere (1-loc, 2-locuri, Lux), pachetele de tratament și disponibilitatea pe date.
- **FR-2:** La inițierea plății, sistemul `MUST` bloca temporar camera selectată timp de 15 minute (*inventory hold*) și `MUST` o elibera automat dacă plata expiră.
- **FR-3:** Sistemul `MUST` confirma rezervarea doar după validarea webhook-ului semnat de la Procesatorul de Plăți (sau confirmarea Recepției), cu operații idempotente.
- **FR-4:** Sistemul `MUST` izola datele: un Oaspete accesează doar propriile rezervări; Recepția gestionează întregul inventar.
- **FR-5:** Sistemul `MUST` trimite confirmarea rezervării prin Email/SMS.

### `SHOULD`
- **FR-6:** Dacă Redis sau serviciul de notificări este indisponibil temporar, sistemul `SHOULD` continua să preia rezervări (notificările se retrimit asincron).
- **FR-7:** Interfața `SHOULD` fi disponibilă în română, rusă și engleză.

### `MUST NOT`
- **FR-8:** Sistemul `MUST NOT` permite suprarezervarea unei camere.
- **FR-9:** Sistemul `MUST NOT` stoca numere de card bancar sau CVV.
- **FR-10:** Cache-ul public `MUST NOT` stoca date personale ale oaspeților.

---

## 3. Cerințe de calitate și estimări de workload

### Obiective de calitate

| Atribut | Măsură | Țintă | Condiție |
| :--- | :--- | :--- | :--- |
| **Latență citiri (p95)** | Timp răspuns API | **$\le 500\text{ ms}$** (p50 $\le 150\text{ ms}$) | Catalog și căutare disponibilitate |
| **Latență rezervare (p95)** | Timp răspuns API | **$\le 1\,200\text{ ms}$** | Creare *hold* și confirmare rezervare |
| **Disponibilitate (Sezon)** | Intervale de 1 min funcționale | **99.9%** ($\approx 43\text{ min}$ / 30 zile) | Mai–septembrie, 24/7 |
| **Disponibilitate (Extrasezon)** | Intervale de 1 min funcționale | **99.5%** ($\approx 3,6\text{ h}$ / 30 zile) | Octombrie–aprilie |
| **Consistență inventar** | Suprarezervări | **0 *double-bookings* (ACID)** | Tranzacții pe PostgreSQL Primary |
| **Consistență cont (RYW)** | Vizibilitate imediată după HTTP 2xx | **100%** în aceeași sesiune | Citire din PostgreSQL Primary |

### Estimări de workload (RPS)

Formula: $\text{RPS} = \text{Utilizatori concurenți} \times \text{Pondere} \times \frac{\text{Acțiuni}}{\text{Secunde}}$.

| Operație | Extrasezon (50 util.) | Sezon Normal (300 util.) | Vârf Sezonier (1.500 util.) |
| :--- | :---: | :---: | :---: |
| **Catalog & Detalii** | 7,5 RPS | 45,0 RPS | 225,0 RPS |
| **Căutare disponibilitate** | 3,0 RPS | 18,0 RPS | 90,0 RPS |
| **Cont personal & Rezervări (Read)** | 0,5 RPS | 3,0 RPS | 15,0 RPS |
| **Hold, Plăți & Recepție (Write)** | 0,5 RPS | 3,0 RPS | 15,0 RPS |
| **Total** | **11,5 RPS** | **69,0 RPS** | **345,0 RPS** |

**Ipoteze:** ~250–300 de locuri/camere, baza de date $< 50\text{ GB}$ în 5 ani, peste 95% din trafic sunt citiri.

---

## 4. Arhitectura sistemului

### System Context View

```mermaid
flowchart TD
    Guest["Oaspete / Pacient"]
    Staff["Recepție Stațiune Balneară"]
    Sys["Platforma bucuriasind.com"]
    Pay["Procesator Plăți"]
    Notify["Serviciu Email / SMS"]

    Guest -->|"Caută și rezervă"| Sys
    Staff -->|"Gestionează inventar"| Sys
    Sys -->|"Plată & Webhook"| Pay
    Sys -->|"Confirmări & Vouchere"| Notify
```

### Container View

```mermaid
flowchart LR
    Web["Web App / Portal Recepție"]
    API["Backend API (Stateless)"]
    Redis[("Redis Cache")]
    PG[("PostgreSQL Primary + Replica")]
    Worker["Worker (Hold TTL & Notificări)"]
    Ext["Plăți & Email/SMS"]

    Web -->|"HTTPS / JSON"| API
    API -->|"Cache catalog"| Redis
    API -->|"Tranzacții ACID & Citiri"| PG
    API -->|"Inițiere plată"| Ext
    Worker -->|"Expirare hold & Outbox"| PG
    Worker -->|"Trimite notificări"| Ext
```

### Sursa de adevăr (*State Settlement*)
- **PostgreSQL Primary** este singura sursă de adevăr pentru: `daily_inventory`, `inventory_holds`, `reservations`, `payment_transactions` și `notification_outbox`.
- **PostgreSQL Read Replica** preia citirile grele de catalog și rapoartele recepției.
- **Redis** este cache efemer (TTL 30–60s) pentru paginile publice; dacă se golește, datele se refac din PostgreSQL fără pierderi.

---

## 5. Fluxul principal și gestionarea eșecurilor

### Flux principal: Rezervare cameră + pachet de tratament

```mermaid
sequenceDiagram
    actor Oaspete
    participant API as Backend API
    participant PG as PostgreSQL
    participant Pay as Procesator Plăți
    participant Worker as Worker Notificări

    Oaspete->>API: POST /api/v1/reservations/hold (dates, roomType, packageId)
    API->>PG: Tranzacție: verifică stoc + creează hold (15 min)
    PG-->>API: Hold creat (holdId)
    API->>Pay: Creează sesiune plată
    Pay-->>API: checkoutUrl
    API-->>Oaspete: 201 Created (checkoutUrl)

    Note over Oaspete,Pay: Oaspetele plătește cu cardul

    Pay->>API: Webhook plată reușită (HMAC + holdId)
    API->>PG: Tranzacție: confirmă rezervare + salvează outbox
    PG-->>API: Commit OK
    API-->>Pay: 200 OK

    Worker->>PG: Citește outbox
    Worker-->>Oaspete: Email/SMS confirmare + Voucher
```

- **Punctul de succes:** `COMMIT` în PostgreSQL care trece rezervarea în `CONFIRMED` și scrie în `notification_outbox`.

### Eșecuri dependențe și efectul vizibil pentru utilizator

| Dependență eșuată | Comportament sistem | Rezultat vizibil utilizatorului |
| :--- | :--- | :--- |
| **Procesator Plăți** | Hold-ul rămâne activ 15 min; API-ul reîncearcă verificarea plății fără dubluri (`Idempotency-Key`). | Mesaj: *„Plata nu a putut fi procesată. Camera rămâne blocată 15 min — reîncercați.”* |
| **Email / SMS** | Rezervarea rămâne confirmată; Worker-ul retrimite automat din `notification_outbox`. | Confirmarea și voucherul apar imediat pe ecran; emailul sosește cu întârziere. |
| **Redis Cache** | Fallback automat pe PostgreSQL Read Replica. | Site-ul funcționează normal, cu o ușoară creștere a timpului de răspuns. |
| **PostgreSQL Primary** | Rezervările returnează HTTP 503; catalogul public rămâne accesibil din cache/replică. | Oaspetele poate vedea ofertele, dar rezervarea afișează mesaj de mentenanță temporară. |

---

## 6. Comparație între 2 opțiuni și decizia luată

| Criteriu | Opțiunea A: Monolit Modular + PostgreSQL + Redis + Worker *(Selectată)* | Opțiunea B: Microservicii separate + Kafka |
| :--- | :--- | :--- |
| **Zero *Double-Booking*** | Simplu: o singură tranzacție ACID în PostgreSQL. | Complex: necesită tranzacții distribuite (Saga). |
| **Scalabilitate (345 RPS)** | Acoperit ușor cu 2–4 instanțe API și 1 Read Replica. | Acoperit, dar cu latență internă suplimentară. |
| **Cost & Mentenanță** | Redus, potrivit pentru o echipă mică (2–4 ingineri). | Ridicat (orchestrare, broker Kafka, multiple DB). |

### Decizia
**Se alege Opțiunea A (Monolit Modular Stateless + PostgreSQL + Redis + Worker).**

- **Motivul decisiv:** Garantează cel mai simplu și sigur zero *double-booking* prin tranzacții ACID locale, cu cost operațional minim pentru scala stațiunii balneare.
- **Consecință negativă explicită:** Toate modulele împart aceeași bază de date și același deploy; o interogare grea de raportare sau o migrare DB neoptimizată poate afecta temporar latența rezervărilor dacă nu se izolează corect pe Read Replica.

---

## 7. Riscuri și întrebări deschise

| # | Risc / Întrebare | Owner | Acțiune următoare | Deadline |
| :--- | :--- | :--- | :--- | :--- |
| **R-1** | Rezervări telefonice notate pe hârtie de recepție pot cauza *double-booking*. | Manager Recepție | Introducerea obligatorie a tuturor rezervărilor în Panoul Recepției înainte de confirmare. | Înainte de lansarea Beta |
| **R-2** | Plată finalizată în minutul 16, imediat după expirarea *hold*-ului de 15 min. | Backend Lead | Adăugarea unei ferestre de grație de 3 min + alertă/rambursare automată dacă stocul s-a epuizat. | Înainte de Sprint 3 |
| **R-3** | Capacitatea cabinetelor de tratament poate fi mai mică decât numărul de camere libere. | Director Medical & Backend | Adăugarea cotelor zilnice pe pachete medicale în `daily_inventory`. | Înainte de Sprint 1 |
| **Q-1** | Care este politica exactă de anulare și rambursare parțială a avansului? | Direcția Stațiunii Balneare | Aprobarea regulilor contractuale pentru implementarea rambursărilor. | Cu 2 săptămâni înainte de lansarea v19 |
| **Q-2** | Este necesară validarea online a biletelor subvenționate CNAS / sindicate în iterația următoare (v20)? | Product Manager | Colectarea cerințelor de la contabilitate după lansarea v19. | 30 de zile post-lansare |
