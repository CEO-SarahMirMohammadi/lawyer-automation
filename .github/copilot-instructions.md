# Copilot Repository Contract — mandatory

You are the implementation engineer. The product scope and architecture are documented. Do not redesign or silently change them.

## Before every task

1. Read this file, `README.md`, `docs/PROJECT_SPEC.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, and the current phase in `docs/ROADMAP.md`.
2. Read only the relevant pipeline/module documents; do not dump or reread the entire repository unnecessarily.
3. Inspect existing files before editing. Preserve working behavior and the supplied homepage's existing visual identity.
4. State the phase and exact files to create/change before implementation.
5. If a requirement is genuinely contradictory or a critical decision is missing, ask one concise question instead of inventing.
6. Follow the latest explicit user authorization when it supersedes an older repository instruction or architectural decision. Do not reinstate a superseded restriction.

## Fixed technical decisions

- Python 3.12, Django 5.2 LTS, server-rendered templates.
- SQLite WAL + FTS5 for the initial single-lawyer installation.
- Durable job/outbox tables in SQLite; lightweight management-command workers; systemd timers/cron for scheduling.
- One isolated deployment/database/filesystem/key/domain per lawyer. No SaaS or multi-tenant architecture.
- Vanilla JS; HTMX only for small progressive enhancements. No React/SPA.
- No Redis, Celery, Docker dependency, microservices, Kubernetes, GraphQL, generic repository layer, or unnecessary framework.
- Modules own their models and migrations. Cross-module access only through documented service interfaces/DTOs or integration events. Never import another module's ORM models for writes.
- Keep business rules in application/domain services, not views, templates, signals, or tasks.
- Views validate/bind input, call services, and render.
- All background handlers must be idempotent, bounded, retryable, observable, and safe after process restart.
- All timestamps UTC-aware; court dates are date-only and displayed/entered in Jalali.
- Authorization and ownership checks occur in service/use-case layer, not only UI.

## Homepage modification — limited user authorization

`app/templates/public/index.html` is the user's authoritative supplied homepage.

### Authorization and supersession

- The previous absolute byte-for-byte immutability requirement for `app/templates/public/index.html` is superseded by the user's explicit authorization dated 2026-11-27.
- The homepage may be modified to connect it to existing application pages and backend features implemented through Phase 3.
- This authorization takes precedence over older repository instructions, ADRs, acceptance criteria, and documentation that prohibit these specific modifications.
- Do not interpret an older checksum requirement or preservation instruction as a reason to refuse this authorized work.
- The previous SHA-256 checksum is historical information only. Byte-for-byte equality is no longer an active acceptance requirement.

### Permitted modifications

- Connect relevant homepage sections to real, existing application routes and features available through Phase 3.
- Correct invalid or outdated internal links.
- Add minimal, visually consistent buttons and calls to action (CTAs) in appropriate homepage sections.
- Use Django named URL reversing (`{% url 'route_name' %}`) for internal links instead of hardcoded internal URLs.
- Use only routes verified against the actual Django URL configuration.
- Keep links and actions consistent with actual user roles and permissions.

### Design preservation requirements

- Preserve the homepage's existing visual identity and overall design.
- Retain its existing charcoal/near-black surfaces, metallic gold, cream text, Vazirmatn + Nastaliq typography, thin gold borders, subtle ambient light, and restrained reveal/motion.
- Preserve existing imagery, SVG artwork, animations, typography, color palette, layout, spacing, and responsive behavior wherever possible.
- New buttons and CTAs must be minimal and consistent with the existing theme.
- Do not perform an unrelated redesign, replace the homepage, or introduce another visual identity.
- Do not remove existing design elements merely to simplify implementation.

### Scope restrictions

- This authorization covers homepage integration with existing functionality through Phase 3 only.
- It does not authorize new product features, architectural changes, unrelated refactoring, or Phase 4 implementation.
- Do not claim that a page, booking flow, payment flow, or service exists unless its actual route and functionality have been verified.
- Do not expose private lawyer routes or client records to unauthorized users.
- Preserve all existing authentication, MFA, role checks, ownership checks, and access-control rules.

## Security rules

- Never trust client-supplied user IDs, ownership, appointment amount, payment status, file path, or role.
- Private files stay outside web root and are served only after authorization.
- Validate extension, MIME and magic bytes; enforce size/page limits.
- Never log PII, case/document contents, OTPs, tokens, secrets, payment credentials or full phone numbers.
- No secrets in git. Use environment variables / deployment secret file.
- Apply CSRF, secure cookies, rate limits, safe redirects, output escaping, and audit sensitive actions.
- Do not claim encryption, integration, backup, OCR or payment works unless implemented and tested.
- Ask AI workflow has no server-side AI API, no upload to AI, and requires preview + explicit lawyer confirmation.

## Token and scope discipline

- Work on one requested phase or explicitly authorized task only. Never implement future phases early.
- Prefer small vertical slices and minimal diffs.
- Do not print entire files, long explanations, or repeat documentation.
- Do not add dependencies without explaining why they are essential.
- Run focused tests and report exact commands/results. Never claim tests passed if not run.
- At phase completion, list changed files, tests, limitations, and manual configuration, then STOP for approval.
- Never Stage, Commit, Push, or Deploy unless the user explicitly authorizes that action.
- Do not modify production data or perform destructive operations without explicit authorization.
