# Security and confidentiality baseline

Client case files are confidential. This is a minimum specification; do not claim a control is implemented until tested.

## Temporary staging boundary

Render + Neon support is configuration-only preparation; no service has been deployed and PostgreSQL integration is not yet verified. Keep staging isolated with its own disposable Django/TOTP/Archive keys, database, and private persistent Archive volume. Never use client data or local/production key material in staging. Render's free web service has ephemeral local storage and cannot host persistent Archive ciphertext; use synthetic samples only until a persistent private disk is attached and restore procedures are tested.

Phase 1 now uses transaction-scoped PostgreSQL advisory locks for per-mobile login and OTP verification, and a shared lock for the installation-wide OTP request limit. Lock IDs are derived from a secret-keyed HMAC, not raw mobile/IP values. SQLite retains write-reservation behavior for local compatibility. Deterministic concurrency tests currently pass on SQLite only; do not treat PostgreSQL-backed public authentication as safe until they pass on PostgreSQL.

At Render, trust forwarded headers only after verifying the immediate proxy peer ranges and listing them in `OTP_TRUSTED_PROXY_IPS`; `DJANGO_TRUST_PROXY_HEADERS` must not bypass `TrustedProxyHeadersMiddleware`. Keep HTTPS redirect, secure cookies, CSRF origin restrictions, explicit hosts, and HSTS enabled. Do not place `DATABASE_URL` or key material in source, build logs, command arguments, or application diagnostics.

## Identity and sessions

- Client OTP: six digits, short expiry, one-time use, hashed at rest, bounded attempts/rate, generic responses.
- Lawyer: strong password + mandatory TOTP 2FA and recovery codes.
- Lawyer password/factor attempts and the Django Admin login use the same `LoginAttempt` lockout policy. PostgreSQL uses a transaction-scoped lock keyed by a secret-keyed digest of the normalized mobile; SQLite creates a temporary write reservation before checking the failure window.
- Secure, HttpOnly, SameSite cookies; HTTPS; CSRF on state-changing forms; session expiry/revocation.
- Role and object ownership checked in application services for every read/write/download.
- In local `DEBUG=True`, an OTP may be shown in the local response for development only. Production requires an explicitly configured delivery backend; no SMS provider is included or claimed in Phase 1.
- TOTP secrets use AES-256-GCM with a fresh 12-byte random nonce, the account UUID as associated data, and authentication-tag verification on every decrypt. `TOTP_ENCRYPTION_KEYS` is a JSON object mapping key versions to Base64 encodings of exactly 32 random bytes; `TOTP_ACTIVE_KEY_VERSION` selects the key for new encryption. The legacy `TOTP_ENCRYPTION_KEY` setting is read as version `1` only when no keyring is configured. Keys remain outside the database and source control.
- The AES keyring must use key material independent from `DJANGO_SECRET_KEY`; production startup rejects direct reuse, including a 32-byte value represented as Base64. Generate both independently and store them in the deployment secret store, never in the same source-control file.
- Key rotation requires an operator-created, restore-tested offline backup of both database and keyring. Configure old and new key versions together, switch the active version, then run `python manage.py rotate_totp_key --backup-verified`. That flag is an operator attestation only; the command cannot inspect or verify a backup. The command verifies decryption/re-encryption inside one transaction and rolls back on inconsistency. It never removes keys; keep old keys configured until a post-rotation backup has itself been restored and verified. Do not remove a prior key while any row refers to its version.
- Migration `accounts.0004_prevent_totp_security_state_downgrade` is intentionally irreversible. Do not downgrade the schema or remove the `last_accepted_timestep`/`key_version` state. To roll back application code, restore the paired database and keyring backup from before deployment; see `docs/DEPLOYMENT.md`.
- TOTP acceptance stores the last accepted time-step and advances it with a conditional database update. A time-step must be newer than the stored one; the ±1 validation window does not permit replay. Recovery codes and OTP challenges are consumed with conditional updates that require an unused row and verify the affected-row count.
- OTP requests are throttled in a 15-minute window by mobile (3), source IP (10), and installation-wide total (100). Source IP hashes are keyed with the application secret; expired IP throttle records are pruned. Forwarded addresses are trusted only when the immediate peer is in `OTP_TRUSTED_PROXY_IPS`; without an explicit allowlist, the request peer is used and forwarded headers are stripped.
- Failed lawyer/Admin authentication is capped at five failures in the 15-minute window. Reservation and failure updates are transactional. PostgreSQL serializes by mobile; OTP failure recording takes the same lock so it cannot race the aggregate threshold.
- A completed authentication clears prior failed-login rows for that mobile before it records success. Password-only Admin/lawyer authentication does not clear failures; successful MFA (or verified client OTP) does. PostgreSQL success resets take the same per-mobile lock; SQLite continues to serialize writes.
- Account authentication data belongs to `accounts.User`; client names/contact email belong only to `clients.ClientProfile`. A pre-registration mobile is temporary and cleared after OTP-verified linking.
- Clients application services accept an Accounts-issued `ActiveClientIdentity`, not a caller-supplied user ID. Accounts issues this context only for an active client, and Clients revalidates the account status, role and mobile before profile operations.

## Cases and files

- Every Case is linked to its required `ClientProfile`; responsibility derives from the single Primary Lawyer of the isolated deployment. Do not copy client identity, lawyer ID or tenant ID into Case/Document.
- Every Document belongs to a Case only. Client access traverses `Document → Case → ClientProfile`, and all ownership checks happen in application services.
- New document visibility is `LAWYER_PRIVATE`. An authorized lawyer explicitly changes it to `CLIENT_VISIBLE`; every change is audited. Missing/invalid values are private for client reads.
- Archive format v1 is the approved `LAWARC01` container documented in `docs/ARCHIVE_FORMAT_PROPOSAL.md`. Each version uses a random DEK, AES-256-GCM chunk/manifest authentication, document/version/name/MIME AAD and an AES-256-GCM-wrapped DEK. Each wrap uses a fresh 12-byte nonce, 16-byte tag and AAD binding the wrap format, KEK version, document UUID and version UUID. The Archive KEK is versioned, independently sourced from environment/deployment secrets, and rejected at startup if it aliases Django or TOTP key material. The TOTP keyring remains separate and unchanged.
- Ciphertext is stored under an opaque UUID-derived name outside the application/static/web root. Download requires service-layer role/ownership checks, decrypts and authenticates all chunks and SHA-256 into a private mode-0600 staging file, and only then creates an attachment response. Integrity/key/storage failures return no partial plaintext. A nonblocking staging lock serializes private plaintext staging and the configured quota/free-space checks fail closed.
- Phase 2 allows upload only by an authenticated lawyer through CSRF-protected POST routes; clients have no upload route. A custom Django upload handler accepts one `file` part, enforces the 100 MiB limit while streaming, and writes to a random-name staging file under the private Archive root. On POSIX, the staging directory is mode `0700` and files are mode `0600`; the configured production Archive root must remain outside the application/web root. Normal request close, interrupted-upload handling and startup cleanup remove temporary plaintext. This is not a process sandbox and provides no CPU/time isolation; no file is executed or sent to an external service.
- The upload allowlist is exactly PDF (`.pdf`), JPEG (`.jpg`/`.jpeg`), PNG (`.png`) and DOCX (`.docx`). Browser-provided MIME is ignored; the server derives a type from its bounded signature/basic-container checks and rejects extension/signature mismatches, empty files and content over 100 MiB. JPEG checks only its leading/trailing markers; PNG checks its signature, IHDR dimensions/CRC and IEND marker without decoding. PDF checks a header, basic `startxref`/xref shape, trailing EOF and a raw `/Encrypt` marker. This can reject common encrypted or incomplete PDFs but is not a complete PDF parser and cannot guarantee detection of all encrypted or malformed PDFs.
- DOCX validation reads bounded ZIP central-directory metadata only; it checks entry count, required member names, unsafe paths, encryption flags and known macro payload names. It does not extract or decompress entries, read XML payloads, verify CRCs or prove the document is fully valid. DOCM, GIF, ZIP, SVG, HTML, scripts, executables and every other extension are rejected. No preview, conversion, OCR, extraction or automated document processing is performed. A valid signature/basic structure is not a malware-safety guarantee; these accepted limitations are recorded in ADR-017.
- Each accepted version has a durable pending state before ciphertext writing. Ciphertext is fsynced and atomically renamed before the current-version pointer is updated. `reconcile_archive_versions` can authenticate and finalize a complete pending container after a crash; incomplete uploads remain unexposed and do not replace the previous current version.
- KEK rotation verifies ready content and re-wraps only the DEK under a row-level transaction; it does not rewrite ciphertext. A partial rotation is resumable with all required KEKs configured. The former AES-KW envelope is legacy-read-only and is migrated to GCM by this same operation. `--backup-verified` is only an operator attestation, not proof of backup existence, integrity or restorability. No key is auto-deleted. Old KEKs may be removed only after proving that every dependent file and retained backup can be restored without them and receiving separate independent approval; no application command performs or approves key deletion.
- Accepted upload bytes are passed unchanged to the existing `LAWARC01` encryption/version service; the staging plaintext is private and temporary. Downloads continue to require service-layer authorization, full Archive authentication and attachment responses. No client upload, public storage URL, inline PDF/DOCX preview or user-supplied storage path is introduced.
- Ordinary Trash restore is available for 30 calendar days after Soft Delete. Expiry does not permit automatic Hard Delete, DEK removal or backup cleanup. No purge worker is implemented; Hard Delete policy is pending.
- Metadata detail views, visibility changes, Trash and restore are audited. Do not log filenames or document contents unless an approved privacy policy explicitly allows the necessary metadata.

## Deadlines and dashboard (Phase 3)

- Deadline pages and actions are lawyer-only. Client identities receive no deadline list, detail, dashboard, or mutation endpoint.
- A Deadline belongs only to a Case; the service validates lawyer access to the Case and deadline before reading or mutating it. No client-supplied ID is treated as authorization.
- Deadline create/update/status changes and soft deletion record audit actor/action/field names. Soft-deleted rows remain stored; there is no hard-delete command or scheduled cleanup.
- Jalali date and local clock input are converted using `SITE_TIME_ZONE` (default `Asia/Tehran`) to timezone-aware datetimes. No automatic legal calculation, holiday adjustment, OCR suggestion, scheduled reminder, or notification delivery is implemented.

## Web

HTTPS, one-year HSTS, secure headers, restrictive CSP compatible with the current homepage, rate limits, safe redirects, server-side validation and output escaping. HSTS subdomains and preload remain disabled until all affected hosts are confirmed HTTPS-ready. If TLS terminates at a reverse proxy, set `DJANGO_TRUST_PROXY_HEADERS=1` only with explicit `OTP_TRUSTED_PROXY_IPS`, a proxy that overwrites forwarded headers, and network controls preventing direct public access to the application origin. Production fails configuration if key material or proxy trust prerequisites are invalid.

## Logs and data minimization

Never log case/document contents, names, national IDs, full phone numbers, OTPs, tokens, payment secrets, API keys or Telegram linking codes. Use safe error codes and request IDs. Notifications contain no client names or sensitive details.

## External data/services

- Zarinpal verification is server-to-server using official current docs; never trust browser callback alone.
- Telegram relay uses HMAC + timestamp + nonce/replay protection; bot token stays on relay.
- RSS only from registered HTTPS sources; block redirects to private/loopback IPs.
- Ask AI never sends content from server; lawyer previews and confirms before clipboard copy.

## Backup and incident response

Daily encrypted backup, second copy offsite, retention policy and monthly restore drill. Keep encryption keys separate. Document revoke sessions, rotate keys/secrets, inspect audit logs and notify responsible lawyer after incident.

## Release gate

Before real client data: independent security review, IDOR tests, file encryption/recovery tests, backup restore test, 2FA verification, TLS/header review and privacy/contract text matching actual behavior.
