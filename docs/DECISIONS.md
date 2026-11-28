# Architecture decisions (ADR)

- ADR-001 — Django 5.2 / Python 3.12: accepted for integrated auth/forms/ORM/admin and lower Copilot context/integration cost.

- ADR-002 — one isolated installation per lawyer: accepted; no tenant_id or shared client database.

- ADR-003 — server-rendered templates: accepted; Vanilla JS and limited HTMX only. The previous homepage immutability requirement in this ADR is superseded by ADR-019 (2026-11-27). All other technical decisions in this ADR remain active.

- ADR-004 — SQLite WAL + FTS5: accepted for initial single-lawyer low-concurrency deployment. Single-writer limit is explicit; PostgreSQL migration requires measured evidence and a new ADR.

- ADR-005 — durable SQLite jobs/outbox + systemd/cron: accepted to avoid Redis/Celery services on small VPS. Workers are bounded, restart-safe and idempotent.

- ADR-006 — local OCR only: accepted; PDF text layer then Tesseract fas+eng.

- ADR-007 — no LLM/API in phase 1: accepted; Ask AI is preview + anonymize + clipboard only.

- ADR-008 — optional articles disabled by default.

- ADR-009 — encryption implementation requires human review; no custom cryptography.

- ADR-010 — homepage exact preservation: its previous absolute homepage immutability requirement is superseded by ADR-019 (2026-11-27). This supersession applies only to homepage immutability; unrelated technical and architectural requirements remain active.

- ADR-011 — client identity ownership: `accounts.User` owns authentication identity and role; `clients.ClientProfile` owns client personal/contact data. A Case has a required ClientProfile FK and no duplicate identity fields or `cases_clients` table.

- ADR-012 — single-lawyer Case responsibility: each isolated deployment has one Primary Lawyer; Case responsibility derives from that deployment. No `responsible_lawyer_id`, `tenant_id` or duplicated lawyer owner field on Case or Document. Future multi-lawyer support needs a separate approved design.

- ADR-013 — Archive ownership and visibility: Document has a required Case FK only, with no `client_profile_id` or `ClientId`. New documents default to `LAWYER_PRIVATE`; only an authorized lawyer action may set `CLIENT_VISIBLE`, every change is audited, and absent/invalid classification is private for client reads.

- ADR-014 — ordinary Trash restore: restore is available for 30 calendar days from Soft Delete. Expiry closes ordinary restore only; it does not authorize automatic Hard Delete, DEK destruction or backup cleanup. No purge worker is implemented.

- ADR-015 — encrypted Archive file format: approved for Phase 2 implementation as specified in `docs/ARCHIVE_FORMAT_PROPOSAL.md`. V1 uses `LAWARC01`, a 34-byte fixed header, 1 MiB AES-256-GCM chunks, an authenticated SHA-256 manifest, canonical document/version/metadata AAD, and accepts zero-byte plaintext at the container layer. Each version has a fresh DEK wrapped with AES-256-GCM under an independently configured, versioned 32-byte Archive KEK; each wrap has a fresh 12-byte nonce, 16-byte tag and canonical AAD binding the wrap version, KEK version, document UUID and version UUID. The owner approved the independent environment/secret-store KEK contract and old-key retention. The former AES-256-KW approval was erroneous and is superseded; existing 40-byte AES-KW envelopes are legacy-only and may be read to migrate them to GCM. KEK rotation re-wraps DEKs without rewriting ciphertext and never deletes keys. Removal requires proof that all dependent files and retained backups restore without the old key, plus separate independent approval. This is a standard-algorithm container format, not a custom cryptographic primitive.

- ADR-016 — PDF acceptance and isolated parser: superseded by ADR-017 for the current Phase 2 receive-and-store workflow. Its stricter full-structure guarantee remains unavailable without an isolated parser and must not be claimed.

- ADR-017 — Phase 2 lightweight Archive upload: owner-approved after selecting `approve_limited_validation`. Enable lawyer-only uploads of PDF, JPEG, PNG and DOCX up to 100 MiB, with server-side extension/signature and bounded container-metadata checks before encryption. Do not trust browser MIME to identify content. Reject common PDF `/Encrypt` markers, missing basic PDF end/xref markers, encrypted DOCX ZIP entries and unsupported formats; this is not complete format validation and cannot guarantee detection of every encrypted or malformed PDF/DOCX. Do not decode images, extract/decompress DOCX entries, execute content, OCR, preview, convert or run a parser sandbox. Store request staging privately and encrypt accepted bytes with the existing LAWARC01 versioning flow. Preserve service-layer ownership/visibility checks and attachment-only authorized downloads. This decision does not change archive cryptography, historical versions, key policy, migration history or client upload prohibition. Any future parsing, preview, extraction, OCR or conversion needs a separate approved risk assessment and implementation.

- ADR-018 — Phase 3 manual deadlines: deadlines are entered and managed by the lawyer and belong to a Case. Due date input/display uses Jalali calendar dates and local time from `SITE_TIME_ZONE`; Django stores timezone-aware datetimes in UTC. The dashboard groups pending deadlines into overdue, remaining today, and the next seven calendar days, and shows completed totals plus real active/archived Case counts and recent Cases. No legal-duration rules, holiday adjustment, OCR suggestions, reminder records/scheduling/delivery, or client deadline access is implemented. Deadline changes and soft deletion record audit metadata; no hard-delete or automatic cleanup is introduced.

## Open decisions

- SMS provider and pricing.
- VPS provider and offsite backup destination.
- Exact lawyer/staff permission matrix.
- Zarinpal merchant configuration and current official API details.
- Whether payment of legal retainers is in scope (not assumed).
- Official yearly holiday datasets and source.
- Hard Delete prohibition/authorization and detailed Soft Delete lifecycle.
- Audit-log retention.
- Primary Lawyer deletion, deactivation, replacement, transfer and account-recovery policy.
- Any future parser, preview, extraction, OCR or conversion requires separate scope and risk approval; none is part of the current upload path.
- Multi-lawyer support in one deployment.

---

### ADR-019 — Limited Homepage Modification Authorization

**Date:** 2026-11-27

**Status:** Accepted

**Decision:**

The user explicitly authorized limited modifications to `app/templates/public/index.html`, superseding the previous absolute byte-for-byte homepage preservation requirement.

The authorization permits integration of existing application pages and backend functionality implemented and approved through Phase 3 only.

**Preservation requirements:**

- Preserve the existing visual identity, color palette, Persian typography, layout, imagery, SVG artwork, animations, spacing, and responsive behavior.
- Use minimal, theme-consistent navigation links and calls to action.
- Use Django named URL reversing for internal application links.
- Verify that every linked route exists and is suitable for its intended audience and authentication requirements.

**Restrictions:**

- No unrelated homepage redesign.
- No unnecessary replacement or modification of existing visual assets.
- No invented, unavailable, or non-functional services or routes.
- No new application features under this authorization.
- No Phase 4 or later implementation.
- No changes to authentication, MFA, authorization, role boundaries, data ownership, database schema, or Archive policies.

The previous homepage SHA-256 checksum is historical information only and is no longer an active homepage acceptance requirement.

**Supersession scope:**

ADR-019 supersedes only the homepage immutability and byte-for-byte preservation requirements in ADR-003, ADR-010, and any conflicting earlier homepage documentation. All unrelated decisions in those ADRs remain active.
