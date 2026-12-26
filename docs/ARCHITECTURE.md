# Architecture

## Components

```mermaid
flowchart LR
  subgraph Clients
    P[Provider app]
    Pt[Patient app]
    A[Org admin]
  end
  IdP[(OIDC IdP\nJWKS)]
  subgraph staffmissive
    MW[Middleware\nheaders · rate limit · body limit · CORS · access log]
    AUTH[auth.py\nJWT/JWKS → Principal from DB]
    API[main.py routes\nobject-level authz]
    CRYPTO[crypto.py\nFernet + HMAC]
    AUD[audit.py\nhash chain]
    CC[guidopress_client.py]
  end
  DB[(PostgreSQL)]
  CUR[guidopress\npublic read API]

  P & Pt & A -->|HTTPS + Bearer| MW --> AUTH --> API
  AUTH -.JWKS cached.-> IdP
  API --> CRYPTO
  API --> AUD
  API --> DB
  AUD --> DB
  A -->|POST /admin/content-pins| API --> CC -->|GET /api/public/content/slug| CUR
```

## Request flow

```mermaid
sequenceDiagram
  participant C as Client
  participant M as Middleware
  participant Au as auth.get_principal
  participant R as Route
  participant D as DB
  C->>M: request (Bearer JWT)
  M->>M: rate limit / size limit
  M->>Au: forward
  Au->>Au: header alg ∈ pinned, kid → JWKS (cache)
  Au->>Au: verify sig, iss, aud, exp, nbf, iat
  Au->>D: people WHERE iss,sub (role/org from DB)
  Au->>R: Principal
  R->>D: load object; check org + participant + active care relationship
  alt denied
    R->>D: audit(denied); commit
    R-->>C: 404
  else allowed
    R->>D: change + audit event (same txn)
    R-->>C: 200 (escaped, decrypted fields)
  end
  M-->>C: + security headers, x-request-id
```

## Data model

```mermaid
erDiagram
  people ||--o{ care_relationships : "provider/patient"
  instruments ||--|{ instrument_versions : "immutable versions"
  people ||--o{ assignments : "provider/patient"
  instrument_versions ||--o{ assignments : "pinned (id, version)"
  assignments ||--o| responses : "one per assignment"
  people ||--o{ message_threads : participants
  message_threads ||--o{ messages : contains
  content_pins }o--|| guidopress : "snapshot slug@revision"
  audit_events }o--o{ audit_events : "prev_hash chain"
```

## guidopress integration

guidopress (`woodrobuda/guidopress`, separate private repo) is the **intended content publisher**: it owns the
draft → review → approve → publish workflow, separation of duties and content audit. staffmissive does
**not** author, review or publish content. Its publishing boundary is deliberately minimal: a
revision-pinned, read-only snapshot.

### Contract

| | |
|---|---|
| Endpoint | `GET {STAFFMISSIVE_GUIDOPRESS_BASE_URL}/api/public/content/{slug}` (guidopress public read API, unauthenticated, published items only) |
| Response | `{"slug", "title", "topic", "audience", "revision", "body", "metadata", "published_at"}` |
| Pinning | An org admin calls `POST /admin/content-pins {"slug", "revision"}`. staffmissive fetches the current published item and **only accepts it if `revision` equals the requested revision**. It stores `title`, `body`, `sha256(body)`, `revision`. |
| Reads | `GET /content/{slug}` serves the stored snapshot to members of that org. guidopress edits, re-publications or withdrawals never change what staffmissive serves until an admin re-pins. |
| Transport | https only in production; 5 s timeout; redirects not followed; slug URL-encoded; response shape validated. |
| Failure | guidopress unavailable / wrong revision / 404 → `409` to the admin; existing pins are unaffected. |
| Trust | Content is treated as untrusted text and HTML-escaped on output. |

```mermaid
sequenceDiagram
  participant Ad as staffmissive admin
  participant CT as staffmissive
  participant CU as guidopress
  Ad->>CT: POST /admin/content-pins {slug, revision: 3}
  CT->>CU: GET /api/public/content/{slug}
  CU-->>CT: {revision: 3, title, body, ...}
  CT->>CT: verify revision == 3, sha256(body)
  CT->>CT: upsert content_pins + audit(content.pin)
  CT-->>Ad: {slug, revision: 3, sha256}
  Note over CU: later publishes revision 4
  participant Pt as patient
  Pt->>CT: GET /content/{slug}
  CT-->>Pt: revision 3 snapshot (unchanged)
```

Future (see ROADMAP): if guidopress adds `GET /api/public/content/{slug}/revisions/{n}`, the client's
`fetch_pinned` can call it directly so historical revisions can be pinned.
