# Feature Design: Rezervarea Camerelor & Pachetelor de Tratament (`bucuriasind.com`)

**Document părinte:** [SYSTEM-DESIGN.md](./SYSTEM-DESIGN.md)  
**Sistem:** Stațiunea Balneară „Bucuria-Sind” (Vadul lui Vodă) — v19 (lansat oficial pe 3 martie 2025)

---

## 1. De ce necesită o proiectare de nivel mediu

Rezervarea unui sejur (cameră 1-loc, 2-locuri sau Lux + pachet de tratament) **nu este un simplu CRUD**, deoarece:

- **Concurență pe camere limitate:** Doi oaspeți pot încerca simultan să rezerve ultima cameră liberă; fără blocare atomică apare *double-booking*.
- **Plată asincronă:** Oaspetele are 15 minute să finalizeze plata la procesatorul extern, timp în care camera trebuie blocată temporar (*inventory hold*) și eliberată automat dacă renunță.
- **Idempotență:** Reîncercările din browser sau webhook-urile duplicate de la bancă nu trebuie să creeze rezervări duble.

---

## 2. Interacțiuni între componente

```mermaid
sequenceDiagram
    actor Oaspete
    participant API as Backend API
    participant DB as PostgreSQL
    participant Pay as Procesator Plati
    participant Notif as Email/SMS

    Oaspete->>API: POST /api/v1/reservations/holds (camera, pachet, date)
    API->>DB: Blocheaza stoc (FOR UPDATE) si verifica disponibilitatea
    alt Camera disponibila
        DB-->>API: Hold creat (TTL 15 min)
        API->>Pay: Creeaza sesiune plata
        Pay-->>API: checkout_url
        API-->>Oaspete: 201 Created (checkout_url)
        Pay->>API: Webhook payment.succeeded
        API->>DB: Confirma rezervarea si converteste hold-ul
        API->>Notif: Trimite confirmare Email/SMS
    else Camera indisponibila
        DB-->>API: Stoc epuizat
        API-->>Oaspete: 409 Conflict (alege alte date)
    end
```

- **Backend API:** Validează cererea, verifică `Idempotency-Key`, orchestrează tranzacțiile și validează semnătura webhook-ului de plată.
- **PostgreSQL:** Sursa de adevăr pentru camere, pachete, hold-uri, rezervări și plăți (Redis este folosit doar ca cache opțional pentru afișarea disponibilității).
- **Procesator Plăți:** Gestionează plata cu cardul (3-D Secure) și notifică rezultatul prin webhook.
- **Email/SMS:** Trimite voucherul asincron (printr-o coadă/outbox), fără a bloca confirmarea.

---

## 3. Date stocate, reguli de corectitudine și acces

### Tabele principale (PostgreSQL)

| Tabel | Cheie & câmpuri principale | Rol |
| :--- | :--- | :--- |
| **`room_types`** | `room_type_id`, `code` (`SINGLE`/`DOUBLE`/`LUX`), `total_rooms`, `price_mdl` | Capacitatea fizică și tariful camerelor |
| **`treatment_packages`** | `package_id`, `medical_profile`, `min_nights`, `price_per_day_mdl` | Pachete de tratament și durata minimă |
| **`reservations`** | `reservation_id`, `guest_id`, `room_type_id`, `package_id`, `check_in`, `check_out`, `status`, `idempotency_key` (UK) | Rezervarea canonică (`PENDING_PAYMENT`, `CONFIRMED`, `EXPIRED`, `CANCELLED`) |
| **`inventory_holds`** | `hold_id`, `reservation_id`, `status` (`ACTIVE`/`CONVERTED`/`EXPIRED`), `expires_at` | Blocare temporară de 15 minute pe durata plății |
| **`payment_transactions`** | `transaction_id`, `reservation_id`, `provider_event_id` (UK), `amount_mdl`, `status` | Jurnalul plăților și protecție contra webhook-urilor duplicate |

### Reguli de corectitudine (invarianți)
1. **Zero double-booking:** Pe fiecare noapte din `[check_in, check_out)`, `reserved_count + held_count <= total_rooms`, verificat atomic cu `SELECT ... FOR UPDATE`.
2. **Hold TTL 15 minute:** Un job periodic (la 60s) expiră hold-urile neplătite (`NOW() > expires_at`) și eliberează automat camera.
3. **Idempotență:** `Idempotency-Key` previne crearea a două hold-uri la dublu-click; `UNIQUE(provider_event_id)` ignoră webhook-urile duplicate.

### Reguli de acces (Least Privilege)
- **Oaspete:** Poate vedea disponibilitatea publică și își poate citi/anula doar propriile rezervări (`guest_id = auth.sub`).
- **Recepție / Admin:** Poate gestiona rezervări telefonice, anulări și rambursări (cu audit), fără acces la datele brute ale cardurilor.

---

## 4. Flux normal și scenarii de eșec

### Flux normal
Oaspetele alege camera, pachetul și perioada $\rightarrow$ Backend-ul creează un `inventory_hold` (15 min) și o rezervare `PENDING_PAYMENT` $\rightarrow$ oaspetele plătește $\rightarrow$ webhook-ul confirmă rezervarea (`CONFIRMED`) și trimite Email/SMS.

### Eșecuri și recuperare
1. **Concurență pe ultima cameră / expirare hold:** Al doilea oaspete primește `409 Conflict` și sugestii de date alternative. Dacă primul oaspete abandonează plata, job-ul de expirare eliberează camera după 15 minute.
2. **Webhook duplicat sau întârziat:** Webhook-ul duplicat este ignorat idempotent (`200 OK`). Dacă plata reușește după expirarea celor 15 minute și camera s-a vândut între timp, sistemul declanșează automat rambursarea (`refund`) și notifică recepția.
3. **Cădere Redis sau serviciu Email/SMS:** Fără Redis, Backend-ul citește direct din PostgreSQL (zero impact pe corectitudine). Fără Email/SMS, rezervarea rămâne confirmată, iar notificarea este reîncercată automat din tabelul `outbox`.

---

## 5. Două alternative viabile și decizia

| Criteriu | Alternativa 1: Blocare tranzacțională în PostgreSQL + Redis cache *(Aleasă)* | Alternativa 2: Lock distribuit exclusiv în Redis (Redlock) + scriere asincronă |
| :--- | :--- | :--- |
| **Zero double-booking** | Garantat ACID direct de baza de date | Vulnerabil la failover / split-brain Redis |
| **Reziliență** | Funcționează și dacă Redis cade | Căderea Redis oprește rezervările |
| **Complexitate** | Scăzută (o singură sursă de adevăr) | Ridicată (reconciliere Redis–DB) |

**Decizie:** Alegem **Alternativa 1**, deoarece garantează zero double-booking cu o arhitectură simplă, perfect dimensionată pentru volumul `bucuriasind.com`.  
**Consecință negativă:** Tranzacțiile concurente pe exact aceeași categorie și perioadă așteaptă secvențial la `FOR UPDATE`, iar eliberarea unui hold expirat poate avea o întârziere de până la 60 de secunde (până la rularea job-ului de curățare).
