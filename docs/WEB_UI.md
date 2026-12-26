# Staffmissive web UI: developer specification

Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.

## 1. Scope and clean-room statement

A care-team and patient web UI over the existing Staffmissive FastAPI API: care relationships, encrypted threads, surveys, assignments and the staff worklist. Added read-only API endpoints where list views were missing: `GET /me`, `GET /provider/instruments`, `GET /provider/assignments`, `GET /admin/care-relationships`, `GET /admin/people`. Each enforces the same capability and relationship checks as the existing endpoints and is audited where it returns clinical data.

The UI was designed new on top of the existing API. No layouts, screen dumps or form definitions from CPI (.frx/BMP), A-Frame, Sapphire or VB forms were copied or consulted for layout; the visual design is the shared "Woods UI" design system used by all seven repositories.

## 2. Architecture

`staffmissive/ui/kit.py` is the shared ASGI UI kit (identical to guidopress's). `staffmissive/ui/app.py` defines the pages; every request calls the API in-process through `httpx.ASGITransport` as the user, so care-relationship authorization (IDOR protection), capabilities, organisation scoping, safety flows (crisis resources, alerts), encryption and audit are the API's. Survey assignment sends a hidden idempotency key so a double submit cannot duplicate an assignment.

## 3. Files

| Path | Purpose |
|---|---|
| staffmissive/ui/app.py | Pages and `create_ui_app()` |
| staffmissive/ui/kit.py | Shared ASGI UI kit |
| staffmissive/ui/__main__.py | `python -m staffmissive.ui` (loopback default) |
| staffmissive/ui/templates/*.html | Jinja2 templates (autoescape, StrictUndefined) |
| staffmissive/ui/static/ui.css | Shared design system |
| staffmissive/main.py | New read endpoints listed above |
| requirements-ui.in, requirements-ui.txt | UI-only dependency (Jinja2), hash-pinned; production requirements and image unchanged |
| tests/test_web_ui.py | Pages, flows, role/relationship negatives, CSRF, headers, logs |
| docs/USER_MANUAL.md, docs/USER_MANUAL.docx, docs/images/ui/ | End-user manual and screenshots |

## 4. Pages and routes

| Method | Path | Minimum role | API used | Purpose |
|---|---|---|---|---|
| GET | / | any | role-specific reads | Overview |
| GET | /worklist | staff | GET /staff/alerts, /provider/assignments | Worklist |
| POST | /alerts/{id}/acknowledge | staff | POST /staff/alerts/{id}/acknowledge | Acknowledge (confirmation) |
| GET | /patients, /patients/{pid} | patients.list | GET /provider/patients, instruments, assignments, trends | Patients and detail |
| POST | /patients/{pid}/assign | surveys.assign | POST /surveys/{instrument}/assignments | Assign (idempotent) |
| POST | /assignments/{id}/cancel | surveys.assign | POST /provider/assignments/{id}/cancel | Cancel (confirmation) |
| GET | /assignments/{id}/result | results.read | GET /provider/assignments/{id}/result | Result |
| GET/POST | /messages, /messages/new, /messages/{tid}, /messages/{tid}/reply | messages.* or patient | /messages/threads[...] | Threads |
| GET/POST | /my/surveys, /my/surveys/{id} | patient | GET /patient/assignments, POST /assignments/{id}/progress, /responses | Answer, save, submit (confirmation) |
| GET | /my/notices | patient | GET /patient/notices | Notices |
| GET/POST | /admin/relationships[/new, /{id}/end] | care.manage | /admin/care-relationships, /admin/people | Care teams (end: confirmation) |

## 5. Running

```bash
pip install -r requirements.txt -r requirements-ui.txt
python -m staffmissive.ui     # 127.0.0.1:8101
```

## 6. Security controls

| Control | Implementation |
|---|---|
| Authentication | Paste an OIDC access token (validated by the API on every call) or, only when the API allows a development identity and is not in production, a development identity |
| Token handling | The access token is held server-side in the session and sent to the API in-process; it never reaches the browser after sign-in |
| Sessions | In-memory, random id rotated at sign-in, idle 15 min, absolute 8 h; an API 401 (expired or revoked token) ends the session |
| Cookie | `ui_session`, `HttpOnly; SameSite=Strict; Path=/`, plus `Secure` with TLS or `--behind-tls-proxy` |
| Authorization | Every page calls the existing API as the user, so role checks, object-level authorization, separation of duties and audit are the API's; the UI adds role checks for page access |
| CSRF | Per-session token on every POST (`hmac.compare_digest`) plus `Sec-Fetch-Site`/`Origin` checks |
| XSS | Jinja2 autoescape for every template; `StrictUndefined`; no JavaScript; strict CSP |
| Headers | CSP `default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'`, nosniff, DENY, no-referrer, no-store, COOP, CORP, Permissions-Policy, HSTS with TLS |
| Input | urlencoded forms only (manual parser, no multipart dependency), 256 KB cap, 200 fields max |
| Abuse | Sign-in limited to 10 attempts per minute per client address |
| Host | Host header allow-list (loopback by default, `--allowed-host` to add) |
| Bind | 127.0.0.1 by default; non-loopback needs TLS (`--tls-cert/--tls-key`) or `--behind-tls-proxy`, and `--allowed-host` |
| Logging | `webui.access`: method, route template and status only; httpx request logging is lowered to WARNING so record ids in API paths are not logged |
| Errors | Generic messages; validation and conflict messages from the API are shown escaped |

## 7. Design system and accessibility

* One local stylesheet (`ui.css`): CSS custom properties, light and dark themes via `prefers-color-scheme`, system font stack, no web fonts, images or remote assets.
* Colour pairs meet WCAG 2.1 AA contrast (4.5:1 text, 3:1 UI components); visible `:focus-visible` outline; skip link; landmarks (`header`, `nav`, `main`, `footer`); every input has a `<label>`; tables have captions and `scope` on header cells; status is never conveyed by colour alone.
* Responsive: wrapping app bar, cards and grids collapse to one column, wide tables scroll inside `.table-wrap`; `prefers-reduced-motion` honoured; print styles hide navigation and forms.
* No JavaScript framework and no JavaScript at all, so the CSP has no `script-src`.

## 8. Testing

`pytest` runs the existing suite plus `tests/test_web_ui.py`: every page per role, the assign → answer → submit → result flow, crisis display, alert acknowledgement, messaging, care-team management, parametrized role negatives, cross-provider IDOR on patients, threads, assignments and results (404), CSRF, headers, escaping and log hygiene. Coverage gate unchanged.

## 9. Extending the UI

Call the API only through `ctx.api.call`; if a list view is missing add a read endpoint that re-uses the existing relationship and capability checks, and add role and IDOR negative tests.

## 10. AI kill switch

The web UI does not use AI. It never imports or calls the optional AI access layer, and it works the same whether AI access is enabled or disabled. The AI kill switch is unchanged: AI access is **off unless `REPO_AI_ENABLED=1`**, and **`REPO_AI_DISABLED=1` always turns it off**, even when a model URL, model name or API key is configured. With AI disabled, every page and workflow in this manual works exactly as described. See [AI_ACCESS.md](AI_ACCESS.md).

## 11. Residual risks and known gaps

* Sign-in is token paste rather than a browser OIDC authorization-code flow.
* Sessions are in memory and single-process.
* Front-desk appointment requests are not yet in the UI (API only).
* Jinja2 is a new, UI-only dependency (pinned with hashes).

## 12. User documentation

The end-user manual is [USER_MANUAL.md](USER_MANUAL.md); `USER_MANUAL.docx` is generated from it with the screenshots embedded. Screenshots live in `docs/images/ui/`.

---

Copyright 2026 Roy Woods.
