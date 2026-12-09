# Architecture — modular monolith

## Stack

Django 5.2 LTS / Python 3.12; Django templates; SQLite WAL + FTS5; Vanilla JS; systemd/cron. Start with standard Django capabilities and the Python standard library. Add only libraries required by a concrete feature.

## Why this stack

Django was selected from the two proposals because its integrated auth, ORM, forms, CSRF, permissions, migrations and admin reduce Copilot context and integration work. The strongest architecture rules from the .NET proposal are retained: explicit module ownership, contracts, dependency inversion, outbox, idempotency, architecture tests and isolated installs.

SQLite + durable DB jobs replace PostgreSQL + Redis + Celery for the first small per-lawyer deployment to reduce RAM, services and operational burden. SQLite's single-writer limit is an accepted constraint, not a universal scale claim. Use short write transactions and bounded workers. Revisit PostgreSQL only with measured concurrency/volume evidence and an ADR.

## Target layout

```text
config/                  # settings, urls, asgi/wsgi
apps/
  accounts/
  clients/
  cases/
  archive/
  deadlines/
  booking/
  payments/
  calendar_app/
  notifications/
  ocr/
  search/
  legal_news/
  ask_ai/
  articles/              # optional, feature-flagged
  platform/              # SiteProfile, outbox dispatcher, health
common/
  contracts/
  events/
  security/
  persian/
  storage/
templates/
public/                  # public pages, including the supplied homepage
panel/
client/
static/
  app/
  vendor/
app/
  templates/
    public/
      index.html         # supplied homepage; limited Phase 0–3 integration authorized
var/                     # local only; excluded from git
tests/
  architecture/
  unit/
  integration/
  e2e/
deploy/
```

## Module structure

Each app should use only the folders it needs:
`models.py`, `services/`, `selectors.py`, `tasks.py` (or management commands), `forms.py`, `views.py`, `urls.py`, `tests/`, `migrations/`.
Do not create empty ceremonial layers. Each module owns its tables, migrations and business rules.

## Dependency rules

- Views/templates call module application services/selectors; templates contain presentation only.
- A module may use `common` contracts/events and explicitly declared service interfaces.
- A module must not write another module's models/tables.
- Cross-module synchronous reads use narrow service interfaces/DTOs.
- Cross-module asynchronous work uses durable integration events/outbox records in the same transaction as the source change.
- Event delivery is at-least-once; consumers must be idempotent using unique event IDs/dedupe keys.
- `platform` hosts composition and dispatching only; it contains no case/booking domain rules.
- Domain/business calculations must be pure where possible; no direct network or filesystem calls in domain logic.
- Avoid generic repository abstractions, arbitrary plugin systems and circular imports.

## Database

- One SQLite database per installation; WAL, foreign keys, busy timeout and short transactions.
- Table names are app-prefixed where useful; cross-module foreign keys require an explicit ownership decision. The approved Phase 2 path is `Case.client_profile_id → clients.ClientProfile` and `Document.case_id → cases.Case`; do not duplicate client, lawyer or deployment ownership fields.
- UTC-aware timestamps; court dates stored as date-only Gregorian values and displayed/entered in Jalali.
- Use UUIDs for externally exposed IDs; ownership checks are mandatory regardless of ID entropy.
- Each isolated deployment has one Primary Lawyer; Case responsibility is derived from the deployment and has no independent lawyer FK. Client-visible document queries traverse `Document → Case → ClientProfile`.
- Use migrations; never edit an applied migration.
- FTS5 indexes only normalized search text. Trash/purged documents must not appear.
- Before a schema migration in production, take and verify a backup.

## Background processing

Use durable tables for jobs/outbox. Workers claim one job atomically, mark lease/attempt state, process outside long write transactions, then commit result. Reclaim expired leases after crash. Concurrency: OCR=1; notifications/feed/maintenance=1 initially. Retry transient failures with bounded exponential backoff; permanent failures become visible in lawyer panel. Use systemd timers/cron for periodic jobs. No Redis/Celery in initial deployment.

## UI and design

- `app/templates/public/index.html` is served at `/` and may receive only the limited modifications authorized by ADR-019 to integrate existing functionality implemented through Phase 3.
- `/` is rendered by `app.views.homepage` with Django's `render(request, "public/index.html")`; it must not be served as raw bytes or opened via `file://`.
- Homepage internal login links use `{% url 'client_login' %}` and `{% url 'lawyer_login' %}`. These resolve to `/Account/Login` and `/Account/LawyerLogin`.
- Preserve its existing visual identity, color palette, Persian typography, layout, section structure, imagery, SVG assets, animations, spacing and responsive behavior.
- Use minimal, theme-consistent navigation links and calls to action. Internal application links must use Django named URL reversing and must resolve to verified existing routes.
- Do not invent routes, advertise unavailable services, introduce new features, or perform an unrelated redesign under this authorization.
- The homepage must not be wrapped in a layout that modifies its existing DOM or styles.
- Prefer a shared token file (`static/app/tokens.css`) derived from homepage values; do not alter homepage values to fit it.
- Preserve restrained transitions/reveals, gold micro-highlights and responsive RTL layout. Respect `prefers-reduced-motion`.
- Self-host fonts/assets for production reliability. Never use a CDN dependency if a local asset is available.
- JS is small, page-scoped and vanilla. Progressive enhancement only.

## Authorization

Inject current user/role into services. Every use case checks role and ownership. Unknown or non-owned records should generally return not-found to avoid enumeration. `/panel/*` LAWYER/authorized STAFF only; `/client/*` authenticated CLIENT only; public routes explicit.

## Architecture tests

Enforce at least:

1. Apps do not import other apps' models for writes.
2. Templates do not contain business rules or ORM access.
3. Views remain orchestration-only.
4. Domain/service layers do not call external providers directly.
5. Private files are never under public static/media roots.
6. No secrets or prohibited PII in logs.
7. Homepage integration links resolve through Django named URLs, CTAs lead to verified existing features, and the existing visual identity and responsive behavior are preserved.
8. Optional Articles routes are absent when the feature is disabled.
