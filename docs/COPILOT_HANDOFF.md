# Copilot Handoff — Homepage Login Navigation

## Active infrastructure roadmap status — 2026-12-09

The six-phase infrastructure roadmap is recorded in `docs/ROADMAP.md` and is separate from completed product phases. **Infrastructure Phase 1 — PostgreSQL Authentication Concurrency is BLOCKED**: transaction-scoped PostgreSQL advisory locks and deterministic concurrency tests are implemented, and SQLite tests pass, but PostgreSQL tests have not run because no local PostgreSQL server or configured test database/connection was available. PostgreSQL command-line utilities are absent. Do not treat SQLite results as PostgreSQL verification.

The focused SQLite concurrency/identity run passed 28 tests. After restoring the existing hash-locked requirements into the project virtual environment, the full identity/security suite passed all 52 tests. The available test environment is Python 3.11.9; Python 3.12.13 is installed separately but Django is not available in that interpreter.

Current statuses: Phase 1 BLOCKED pending PostgreSQL test evidence; Phases 2–6 NOT_STARTED. The current authorization covers Phase 1 and roadmap registration only. Do not begin later phases without explicit user authorization.

The staging and verification sections below are a pre-Phase-1 snapshot; the active status above supersedes older SQLite-only authentication statements.

## Staging preparation status (pre-Phase-1 snapshot)

The local branch `deployment/staging-preparation` contains uncommitted Render + Neon staging configuration. It has not been deployed, pushed, or migrated remotely. Production/staging settings select PostgreSQL only via `DATABASE_URL`; local settings remain SQLite. Python is pinned to 3.12.13 and dependencies remain hash-locked.

Before any public staging authentication, review and test PostgreSQL concurrency behavior for `apps.accounts.services.run_login_attempt`, which currently relies on SQLite's single-writer serialization. PostgreSQL integration is unverified because no local server was available. Render proxy CIDRs must also be verified before trusting forwarded headers. A persistent private disk is required for Archive; a free Render web service cannot provide one. No SMS/email/payment provider or real OTP delivery is configured.

No files outside the deployment-preparation scope should be modified without a new request. Keep the homepage and its assets untouched, retain the historical checksum reference without rebaselining, and do not deploy, migrate a remote database, commit, or push without explicit authorization.

## Project purpose and architecture

Lawyer-Auto is a Python 3.12/Django 5.2 server-rendered modular monolith with SQLite WAL/FTS5, isolated deployment boundaries, and Phase 0–3 functionality.

## Completed product phases

- Phase 0: foundation and homepage delivery
- Phase 1: identity and access
- Phase 2: cases and Archive
- Phase 3: manual deadlines and dashboard

No later phase was started.

## Homepage login task

The homepage must be served only through Django.

- Homepage view: `app.views.homepage`
- Homepage template: `app/templates/public/index.html`
- Root URL name: `homepage`
- Client login route name: `client_login`
- Lawyer login route name: `lawyer_login`
- Resolved client login path: `/Account/Login`
- Resolved lawyer login path: `/Account/LawyerLogin`

Desktop, mobile and footer login links must use Django named URL reversing. Never open the homepage template directly with `file://` or Live Server.

## Architectural decisions that remain protected

- ADR-019 permits limited homepage integration through Phase 3 while preserving the existing visual identity.
- Authentication, MFA, authorization, ownership and security middleware retain their behavior; Phase 1 changes only database concurrency coordination.
- Database models, migrations, Archive encryption and retention remain unchanged.
- Booking and payment remain Phase 4 and are not implemented.
- No React, Redis, Celery, Docker, microservices or unrelated dependency is introduced.

## Correct development startup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
$env:DJANGO_SETTINGS_MODULE = "config.settings.local"
$env:DJANGO_SECRET_KEY = "<a long disposable local random secret>"
python manage.py runserver 127.0.0.1:8000
```

Open `http://127.0.0.1:8000/`. VS Code may use `Django: local server`; it prompts for the local secret and does not save it.

## Files involved

- `app/views.py`
- `app/templates/public/index.html`
- `app/tests/test_foundation.py`
- `.vscode/launch.json`
- `README.md`
- `docs/ARCHITECTURE.md`
- `docs/ROADMAP.md`
- `docs/CHANGELOG.md`

## Verification

The latest verification used disposable environment values and passed:

- `manage.py test app.tests.test_foundation.HomepageTests -v 2` — 3 tests passed.
- `manage.py test app.tests.test_foundation -v 2` — 6 tests passed.
- `manage.py check` — no issues.
- `manage.py test apps.accounts.tests.test_identity apps.accounts.tests.test_security_controls -v 1` — 46 tests passed.
- Live curl: `/`, `/Account/Login`, `/Account/LawyerLogin` — HTTP 200.
- Browser click-through: `/Account/Login` and `/Account/LawyerLogin` reached their actual pages.
- Browser console: no errors.
- 375px, 768px and 1440px: no horizontal overflow in the live homepage check.

## Known remaining issues

- The current homepage SHA-256 differs from the historical protected reference. It is not an active acceptance requirement under ADR-019; no new checksum baseline was silently accepted.
- Live browser visual and HTTP verification must be performed only against the Django server, not `file://`.

## Current next step

Run the documented authentication concurrency and security regression tests against a disposable local PostgreSQL database, then update Phase 1 only from actual test evidence. Keep deployment and remote migrations unauthorized; do not start infrastructure Phases 2–6 without explicit authorization.
