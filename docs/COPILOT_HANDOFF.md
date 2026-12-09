# Copilot Handoff — Homepage Login Navigation

## Project purpose and architecture

Lawyer-Auto is a Python 3.12/Django 5.2 server-rendered modular monolith with SQLite WAL/FTS5, isolated deployment boundaries, and Phase 0–3 functionality.

## Completed phases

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
- Authentication, MFA, authorization, ownership and security middleware remain unchanged.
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

## Recommended next task

Continue only with the next explicitly approved homepage refinement or Phase 4 planning. Do not start booking or payment implementation by default.
