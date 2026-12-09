# Changelog

## 2026-12-09 — Homepage login navigation

### Problem

Opening `app/templates/public/index.html` directly through `file://` or a static Live Server exposed Django template expressions as literal filesystem URLs. The lawyer and client login buttons did not navigate to Django routes.

### Verified root cause

- `/` returned raw homepage bytes instead of rendering the Django template.
- The homepage source contained named-template URL expressions, which cannot be resolved outside Django.
- VS Code did not have a documented Django runserver launch configuration.
- The homepage login links were not consistently covered by rendered-response tests.

### Technical solution

- `app/views.py` renders `public/index.html` with Django's template engine.
- The homepage uses `{% url 'client_login' %}` for client login links and `{% url 'lawyer_login' %}` for the lawyer link.
- `.vscode/launch.json` starts Django locally at `127.0.0.1:8000` and prompts for a disposable local secret.
- `README.md`, architecture and roadmap documentation explain Django-first development and list the actual login routes.

### Files involved

- `app/views.py`
- `app/templates/public/index.html`
- `app/tests/test_foundation.py`
- `.vscode/launch.json`
- `README.md`
- `docs/ARCHITECTURE.md`
- `docs/ROADMAP.md`
- `docs/CHANGELOG.md`
- `docs/COPILOT_HANDOFF.md`

### Verification

- `manage.py test app.tests.test_foundation.HomepageTests -v 2`: **3 tests passed**; template rendering, named login routes, destination views and both login-page HTTP 200 checks passed.
- `manage.py test app.tests.test_foundation -v 2`: **6 tests passed**; homepage, health, SQLite WAL/foreign keys/busy timeout and FTS5 checks passed.
- `manage.py check`: **no issues**.
- Identity/Security focused suite: **46 tests passed** in 83.617 seconds.
- Live HTTP verification: `/`, `/Account/Login` and `/Account/LawyerLogin` returned **200**.
- Browser verification: desktop client login navigated to `/Account/Login`; footer lawyer login navigated to `/Account/LawyerLogin`; rendered homepage contained no unresolved `{%` template expression.
- Browser console errors: **none**.
- Viewports inspected: **375px, 768px and 1440px**; no horizontal overflow was reported in the live page.

### Limitations

- This task does not add booking, payment, OCR, notification or client-upload functionality.
- The historical homepage SHA-256 remains historical and is not an active acceptance criterion.
