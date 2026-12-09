# Implementation roadmap — gated phases

Do not skip phases. Copilot must stop at each gate for human approval.

## Phase 0 — foundation + homepage delivery

Django project/settings, environment config, SQLite, base static/templates, health endpoint, CI/basic tests, and serve the supplied homepage at `/`.

The homepage may receive limited integration changes for existing application functionality implemented through Phase 3, as authorized by the user on 2026-11-27.

Preserve the homepage's existing visual identity, including its colors, typography, layout, imagery, SVG artwork, animations, and responsive behavior. Use minimal, theme-consistent navigation links and calls to action. Internal links must use Django named URL reversing and must point only to verified, implemented routes.

Unrelated redesigns, new application features, and Phase 4 work are not authorized by this decision.

Build only skeletons needed; no business module logic.

**Gate:** app boots, homepage returns 200, health endpoint returns 200, migrations pass, tests pass, and homepage visual identity and responsive behavior are preserved. Homepage byte-for-byte equality and its previous SHA-256 checksum are no longer active acceptance requirements.

**Homepage login navigation — 2026-12-09:** Completed within the ADR-019 homepage-integration scope. The homepage is now rendered by Django, the desktop/mobile client login links and lawyer footer link use named URL reversing, and the VS Code development path runs Django on `127.0.0.1:8000`. This does not change authentication, MFA, authorization, ownership, database, or Phase 4 features.

## Phase 1 — identity and access

User/roles, OTP dev backend, lawyer 2FA, client profile, permissions.

**Gate:** expiry/replay/rate tests and client A/B isolation.

## Phase 2 — cases and archive

Case CRUD, private notes and events, Archive metadata/version model, visibility audit, ordinary Trash restore, approved `LAWARC01` encryption format, private encrypted storage/download, versioning and content restore.

Lawyer-only web upload is enabled for PDF, JPEG, PNG and DOCX up to 100 MiB. Validation is intentionally lightweight: server-side signatures and basic structure/container metadata only; no image decoding, DOCX extraction/decompression, OCR, preview, conversion or parser sandbox. The checks do not prove complete file integrity or detect every encrypted/malformed PDF. Temporary plaintext uses private request staging; accepted bytes are then encrypted through the existing Archive versioning service. Client upload remains disabled.

**Gate:** Case/Document IDOR tests, service authorization, audit and visibility tests, 30-day restore boundary, format/tag/hash/key-rotation tests, immutable versions and content restore. Upload tests cover allowlist/signatures, size bounds, private staging, service authorization, encrypted persistence and version restore; document the limits of lightweight validation.

## Phase 3 — deadlines and dashboard

Manual lawyer-managed deadlines and a data-backed lawyer dashboard. A deadline belongs to a Case and supports create, view, edit, status change, and soft delete with audit metadata. The dashboard shows active/archived Case counts, overdue/today/next-seven-day pending deadlines, completed counts, and recent Cases. Persian Jalali dates are entered and displayed in the configured local timezone; aware datetimes are stored by Django in UTC.

No automatic legal deadline calculation, holiday adjustment, OCR suggestion, reminder scheduler/delivery, client deadline view, or background job is included. The current Phase 3 implementation provides dashboard deadline projections only.

**Gate:** CRUD/status/soft-delete audit tests, lawyer-only authorization, Jalali/timezone conversion, dashboard date-boundary/count tests, migration checks, and full regression suite.

## Phase 0–3 verification record

The local implementation gates for Phases 0–3 were verified on Python 3.12.13. This is local evidence only; it does not represent a GitHub Actions run.

**Historical homepage record:** The original Phase 0 implementation passed homepage byte-invariant tests. Its historical SHA-256 was `DA0DE6CB2F386D7F72956927A78056181A922CBEA7DF399AB548E1DE16B8CEC0`. Following the user's authorization dated 2026-11-27 and ADR-019, this checksum is retained for historical reference only. It is not an active requirement or acceptance gate.

- **Phase 0 — PASS:** foundation checks passed.
- **Phase 1 — PASS:** identity and single-lawyer enforcement tests pass, including rejection of a second lawyer.
- **Phase 2 — PASS:** case, access-control, Archive integrity/versioning and upload tests pass. Upload remains enabled without a dedicated sandbox. Validation is intentionally lightweight and does not guarantee detection of every encrypted or malformed PDF; DOCX content is not extracted or parsed.
- **Phase 3 — PASS:** deadline CRUD/status, Jalali/timezone, authorization, dashboard counts and date-boundary tests pass. Browser checks on synthetic data verified create/edit/status changes, status filtering and the empty state; dashboard, case list and Archive document list showed no horizontal overflow at mobile and desktop viewport sizes.

## Staging deployment preparation status

Render + Neon configuration has been prepared on `deployment/staging-preparation`; no deployment or remote migration has occurred. This operational preparation does not change phase completion or the SQLite-first product architecture. PostgreSQL integration is unverified, and public authentication must remain blocked until the SQLite-dependent login-attempt serialization behavior is reviewed and tested on PostgreSQL. A verified Render proxy allowlist and persistent private Archive disk are also required before deployment.

Phase 1 implementation update: the preceding note describes the pre-Phase-1 authentication code; PostgreSQL advisory locks now coordinate login and OTP checks. The focused SQLite concurrency/identity run passed 28 tests. After restoring the existing hash-locked dependencies into the project virtual environment, the full identity/security suite passed all 52 tests. PostgreSQL concurrency tests remain unrun because no local PostgreSQL server or configured test database/connection is available; PostgreSQL command-line utilities are absent.

Verification commands and results:

- `manage.py test -v 1` — 126 tests, `OK` (historical verification result).
- `manage.py check` — no issues.
- `manage.py check --deploy` with production settings and disposable environment keys — exit code 0; warnings W005 (HSTS subdomains) and W021 (HSTS preload) remain intentionally disabled pending operational approval.
- `manage.py makemigrations --check --dry-run` — no changes detected.
- GitHub Actions — **NOT RUN**; the local repository has no configured remote.

## Phase 4 — booking and payments

Availability, transactional holds, Zarinpal adapter/callback verification, idempotency.

**Gate:** concurrent booking, forged callback, duplicate callback tests.

## Phase 5 — calendar

12-month Jalali calendar, day details, annual holiday JSON.

**Gate:** month/leap/timezone tests.

## Phase 6 — notifications

Outbox, SMS/Telegram adapters/relay, consent, retries.

**Gate:** no consent/no send, replay, dedupe and safe-content tests.

## Phase 7 — OCR and search

Local PDF extraction/Tesseract worker, OCR state machine, FTS5 and similar-case ranking.

**Gate:** Persian fixtures and worker bounds; any permanent retention cleanup and corresponding index behavior requires a separately approved policy first.

## Phase 8 — private legal news

RSS registry/fetch, SSRF protection, excerpts and source links.

**Gate:** malformed feed, unsafe redirect, dedupe and private access tests.

## Phase 9 — Ask AI preparation

Context builder, anonymization, preview/confirmation, clipboard/open.

**Gate:** no AI network traffic, length limits and warning tests.

## Phase 10 — optional articles

Feature flag off by default, human approval, similarity and SEO.

**Gate:** cannot publish without approval.

## Phase 11 — production hardening

Deployment, TLS, systemd, backups, restore drill, monitoring, security review.

**Gate:** release checklist signed off.

## Six-phase infrastructure roadmap — temporary staging track

This infrastructure track is separate from the product phases above. Its Phase 1 is PostgreSQL authentication concurrency, not the completed product Phase 1 (Identity/Accounts). Future infrastructure phases require explicit user authorization; deployment does not approve public production use.

### Phase 1 — PostgreSQL Authentication Concurrency

**Scope:**

- Fix concurrent Login and OTP handling in PostgreSQL.
- Prevent rate-limit bypass.
- Prevent duplicate OTP consumption.

**Dependencies:** None.

**Acceptance criteria:**

- Successful deterministic PostgreSQL concurrency tests.
- No authentication security regression.

**Current status:** BLOCKED. PostgreSQL advisory-lock handling and deterministic concurrency tests have been implemented. The focused SQLite concurrency/identity run passed 28 tests; the full identity/security suite passed all 52 tests after restoring the existing hash-locked dependencies into the project virtual environment. PostgreSQL concurrency tests have not run because no local PostgreSQL server or configured test database/connection is available; PostgreSQL command-line utilities are absent.

**Evidence required for verification:** Run the deterministic concurrency tests against a disposable local PostgreSQL database; run existing identity/security regression tests and Django checks; record actual passing output. SQLite results alone do not verify this phase.

### Phase 2 — Archive Version Concurrency

**Scope:**

- Fix concurrent creation of archive versions.
- Prevent duplicate or conflicting version numbers.
- Preserve immutable previous versions and audit behavior.

**Dependencies:** Phase 1 VERIFIED.

**Acceptance criteria:**

- Concurrent uploads to the same document do not create version collisions.
- PostgreSQL concurrency tests pass.

**Current status:** NOT_STARTED.

**Evidence required for verification:** Deterministic PostgreSQL tests that issue concurrent uploads to the same document and verify unique sequence numbers, immutable previous content, correct current-version selection, and audit records.

### Phase 3 — Cloudflare R2 Integration

**Scope:**

- Implement private Cloudflare R2 storage through its S3-compatible API.
- Separate temporary local plaintext staging from persistent encrypted archive objects.
- Preserve application-side encryption.
- Preserve existing Archive key management, versioning, access control, and audit contracts.
- Handle retries, interrupted writes, and reconciliation.

**Dependencies:** Phases 1 and 2 VERIFIED.

**Acceptance criteria:**

- Successful real R2 upload and download tests.
- Successful decryption and integrity verification.
- No public object access.
- Temporary and persistent storage are correctly separated.

**Current status:** NOT_STARTED.

**Evidence required for verification:** Real integration tests against an isolated private R2 bucket using synthetic files, including authenticated download/decryption, access denial, interrupted writes, retries, and reconciliation; verify no public object route or URL is used.

### Phase 4 — Independent Backup, Export and Restore

**Scope:**

- Export PostgreSQL database data.
- Export all required archive objects.
- Export and protect the corresponding encryption key material.
- Implement independent restoration of database, objects, and keys.
- Document and test restoration in a separate environment.

**Dependencies:** Phase 3 VERIFIED.

**Acceptance criteria:**

- Successful independent restore.
- All required archive versions can be decrypted after restoration.
- Database metadata, objects, and key material remain consistent.

**Current status:** NOT_STARTED.

**Evidence required for verification:** Restore the database, complete object set, and matching protected keys into a separate environment; authenticate and decrypt every required archive version and verify metadata/object consistency.

### Phase 5 — Integrated Staging Verification

**Scope:**

- Run integrated Django, PostgreSQL, and R2 tests.
- Verify authentication, OTP, archive, permissions, audit, trash, restore, and backup.
- Verify HTTPS, CSRF, secure cookies, proxy trust, and operational behavior.
- Verify resource usage and free-tier limits.

**Dependencies:** Phases 1–4 VERIFIED.

**Acceptance criteria:**

- All required security and operational tests pass.
- No unresolved Critical or High issue remains.
- Independent backup and restoration are verified.

**Current status:** NOT_STARTED.

**Evidence required for verification:** Recorded integrated test results, deployment-security checks, measured resource/quota behavior, and the independently verified restore evidence from Phase 4.

### Phase 6 — Render Deployment and Final Approval

**Scope:**

- Deploy Django to Render.
- Connect Neon PostgreSQL.
- Connect Cloudflare R2.
- Configure environment variables, Gunicorn, static files, and health checks.
- Run migrations and real staging smoke tests.
- Verify archive operations in the deployed environment.

**Dependencies:** Phase 5 VERIFIED.

**Acceptance criteria:**

- Render application operates correctly.
- Neon and R2 connections work.
- Online staging tests pass.
- Final deployment evidence is documented.

**Current status:** NOT_STARTED.

**Evidence required for verification:** Approved deployment record, successful online staging smoke/integration tests, and documented archive operations. Deployment does not constitute approval for public production use; production release requires separate user authorization.
