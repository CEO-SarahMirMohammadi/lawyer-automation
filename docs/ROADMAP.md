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
