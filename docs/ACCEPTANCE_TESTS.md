# Acceptance Tests

## Foundation

- `/` returns HTTP 200 and serves the authorized, current homepage template.
- Homepage navigation links and calls to action resolve to valid, existing Django routes using named URL reversing; no invented or broken internal routes are permitted.
- Homepage links to client and lawyer areas preserve their respective authentication requirements and role boundaries.
- Homepage integration exposes only functionality implemented and approved through Phase 3. No Phase 4 functionality or unimplemented booking, payment, or other services may be presented as operational.
- Homepage modifications preserve the existing visual identity, including color palette, Persian typography, layout, imagery, SVG assets, animations, spacing, and responsive behavior, except for the minimum changes required for approved integration.
- New homepage calls to action and links are minimal and consistent with the existing design; unrelated redesign or replacement of existing visual elements is not permitted.
- Homepage renders correctly on desktop and mobile viewports, including a 375px-wide viewport, without horizontal overflow or broken navigation.
- Homepage visual verification confirms that existing sections, imagery, animations, and responsive behavior remain intact after integration.
- `/healthz` returns minimal health status without secrets.
- SQLite connections report WAL, foreign keys enabled and the configured busy timeout; an isolated FTS5 virtual-table probe can insert and query.
- CI installs the Python 3.12 dependency lock with hashes; a local run is not evidence that GitHub Actions executed.
- Migrations apply on a clean local database.

## Authorization

- Anonymous user cannot access private routes.
- Client A cannot read or mutate Client B records/files/appointments/payments.
- Staff permissions are enforced server-side.

## Phase 2 — Cases

- A Case requires a valid `ClientProfile`; no duplicate client identity fields or separate `cases_clients` relation are used.
- A Case cannot be reassigned by posting a raw profile/user ID; only an Accounts-issued lawyer identity and Clients-issued profile reference are accepted.
- A client sees only their own case title, type and status; notes and internal details are absent, and another client's case UUID returns 404.
- Case type/stage/outcome categories are checked, closed cases require date and outcome, and Jalali input stores Gregorian date-only values.
- Create/update/status/archive events are recorded without copying case-note content into audit metadata.

## Phase 2 — Archive

- `Document.case_id` is required; no Document client profile or lawyer owner ID is stored.
- New document visibility defaults to `LAWYER_PRIVATE`. Only an authorized lawyer can explicitly set `CLIENT_VISIBLE`; every change is audited. Missing/invalid values do not appear in client queries.
- Client A cannot read Document metadata belonging to Client B or any private/trash document; valid visible documents are reached only through the client's own Case.
- Soft Delete records a TrashEntry; restore is allowed before 30 calendar days and denied at/after expiry. Expiry never hard-deletes a Document/Version or removes key material.
- No purge worker or hard-delete path exists.
- Archive format tests cover `LAWARC01`, the fixed 34-byte header, exact 1 MiB chunk framing, authenticated empty content, the 100 MiB ceiling, canonical content and DEK-wrap AAD, 12-byte wrap nonce/16-byte tag, wrong-context and tampered-envelope rejection, truncation, trailing bytes, tag corruption, and chunk reorder/repetition.
- Ready encrypted versions are stored outside web/static roots; missing KEKs or ciphertext/tag/hash corruption fail closed. Download begins only after the complete file has authenticated and SHA-256 matches; no partial plaintext is returned.
- New versions never overwrite ciphertext; current-version changes are atomic, previous versions remain, and restoring an older version preserves its original encrypted bytes and metadata, sets the current pointer and audit row atomically, and rolls back the pointer if audit recording fails. Client download is limited to the owning client and `CLIENT_VISIBLE` documents.
- KEK rotation verifies content, re-wraps DEKs with AES-256-GCM without rewriting ciphertext, converts legacy AES-KW envelopes, and is safe to rerun after partial completion. `--backup-verified` is not proof of backup success. No key is deleted; removal requires recovery proof for every dependent file and retained backup plus independent approval. Pending complete ciphertext can be verified/finalized after a crash; incomplete pending versions do not replace the current version.
- Lawyer-only upload accepts exactly PDF, JPEG, PNG and DOCX, rejects GIF/DOCM/ZIP/SVG/HTML/scripts/executables and other extensions, ignores browser MIME for type detection, rejects extension/signature mismatches and empty files, and enforces 104,857,600 bytes while streaming.
- Upload staging uses a random path under private Archive storage, never a user-supplied path/name; tests cover filename traversal, no public/static placement, interrupted cleanup and multipart/request-field rejection. The upload handler accepts exactly 104,857,600 bytes and rejects the next byte. Endpoint tests require authentication, lawyer MFA and CSRF; encryption and storage-promotion failures must clean staging and preserve the current version.
- Client HTTP list/detail/download routes return no metadata or bytes for private, other-client, missing-document or other-client Case IDs. An authorized client download is byte-identical, attachment-only and carries `X-Content-Type-Options: nosniff`; clients receive no lawyer upload/download authority.
- Lightweight checks are deliberately not complete parsing: PDF checks basic header/xref/EOF and common `/Encrypt` marker; DOCX checks bounded central-directory metadata/encryption flags without extraction/decompression or CRC/XML validation; JPEG/PNG signatures/basic markers are checked without decoding. Tests must prove no image decode or DOCX extraction occurs. Do not claim every malformed/encrypted PDF or DOCX is detected, or call this a sandbox.
- Upload writes through the existing `LAWARC01` encryption/version service; current tests verify byte-exact download, immutable previous version, older-version restore and audit. No archive-format, key-rotation, migration or client-upload policy change is permitted.

## Phase 1 — Identity and clients

- OTP expiry, single-use, maximum attempts and request throttling are enforced.
- Concurrent OTP and recovery-code submissions consume each credential at most once; TOTP time-steps cannot be replayed, and out-of-window codes are rejected.
- OTP request limits are enforced per mobile, trusted source IP and installation-wide; untrusted forwarded-IP headers do not affect attribution.
- OTPs are hashed at rest; Persian/Arabic digits and `+98`/`0098` mobiles normalize consistently.
- Development OTP disclosure occurs only with `DEBUG=True`; production without a configured delivery backend issues no OTP.
- Pre-registered client profiles link only after OTP verification and retain their existing contact data.
- Lawyer access requires password and TOTP or a single-use recovery code; TOTP secrets are authenticated-encrypted.
- TOTP key-version migration requires a verified backup and validates every re-encrypted secret without removing old keys.
- Client profile reads/updates are scoped to the authenticated client; clients cannot access lawyer security routes.
- Logout invalidates the authenticated session.

## Phase 3 — Deadlines and dashboard

- Only an authenticated lawyer can view the dashboard or list/create/view/edit/change-status/soft-delete deadlines; client requests receive no deadline data.
- Deadline create/update requires a Case available to the lawyer; a deadline cannot carry a duplicate ClientProfile relation. Forms accept Jalali date plus local time, reject invalid values, and persist an aware datetime.
- Statuses are Pending, Completed and Cancelled. Create, changes/status changes, and soft deletion record audit metadata; soft delete preserves the row and no automatic purge exists.
- Dashboard active/archived Case counts come from persisted Case data. Pending deadlines are grouped correctly at the local “now”, end-of-day, and seven-day boundaries; completed totals exclude soft-deleted deadlines.
- List filters work for status and Case; malformed Case filters fail closed rather than widening to an unfiltered list. Empty deadline and Case sections render sensible states.
- No legal deadline rules, holiday calculations, OCR-derived suggestions, reminder scheduler/delivery, or client deadline page is present.

## Future files and OCR

- Preview, conversion, OCR, document extraction, malware scanning and automated parsing remain out of scope. Any future content-processing capability needs separate scope and a risk review; current lightweight validation is not evidence that a file is safe to process.
- OCR retry is bounded; any future retention/purge behavior requires its own approved policy.
- OCR text is marked approximate and never auto-creates deadlines.

## Booking/payment

- Two clients cannot reserve the same slot.
- Forged/duplicate callbacks do not confirm twice.
- Amount is sourced server-side; payment amount stored as integer IRR.

## Privacy

- No PII, secrets, OTP, document content in logs.
- Telegram requires explicit consent and safe message templates.
- Ask AI requires preview and explicit confirmation; no server-side AI request.
