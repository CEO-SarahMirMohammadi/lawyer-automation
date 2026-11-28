# Operational pipelines

## 1. Phase 2 Cases and Archive
1. Accounts issues an active lawyer/client identity; each service revalidates role and active status.
2. Case creation accepts a Clients-issued `ClientProfile` reference; the Case stores a required relation and no duplicate client or lawyer ownership ID.
3. Client case queries use the profile linked to the active client identity and return only approved public case fields.
4. Document metadata belongs to a Case only. Default visibility is `LAWYER_PRIVATE`; only an authorized lawyer can change it to `CLIENT_VISIBLE`, with an audit record.
5. Trash records Soft Delete and permits ordinary restore for 30 calendar days. There is no purge job, hard delete, DEK destruction or backup cleanup.
6. File versions use the approved `LAWARC01` v1 container, per-version DEKs wrapped with AES-256-GCM under an independent versioned Archive KEK, private storage and atomic current-version pointers. Wrap nonces are random 12-byte values; the 16-byte tags and canonical per-wrap AAD are verified before content decryption. Downloads fully authenticate ciphertext and SHA-256 into private staging before a response is created.
7. KEK rotation verifies each ready version and atomically re-wraps its DEK in SQLite, also converting legacy AES-KW envelopes to GCM. `--backup-verified` is only an operator attestation and never evidence of backup success. Old KEKs are never removed automatically; removal requires proof of recovery for all dependent files/backups and separate independent approval. Mixed envelope/key versions after an interrupted rotation remain readable when all required keys are configured. `reconcile_archive_versions` verifies and finalizes complete pending ciphertext after a process crash.
8. Lawyer-only upload accepts one file from the PDF/JPEG/PNG/DOCX allowlist, streams it to private random-name staging with a 100 MiB cap, performs bounded signature/basic-container checks, then calls the existing Archive encryption/version service. No image decode, DOCX extraction/decompression, OCR, preview, conversion or file execution occurs. The lightweight checks do not prove complete format validity or detect every encrypted/malformed PDF; this is not a sandbox. Client upload remains unavailable.

## Future upload → secure storage → OCR → search
Every upload checks CSRF and lawyer/case/document ownership before calling the existing encrypted-version service. A successful write creates a new immutable version; it never overwrites an earlier version. OCR and search are later phases; no current Phase 2 pipeline writes OCR text or FTS records. Any future content extraction or preview requires separate scope and risk review.

## 2. Booking → payment → confirmation
1. Client sees server-generated available slots.
2. Transaction reserves slot as PendingPayment with short expiry; enforce no overlap/unique active slot at DB level.
3. Fee is read from server settings; browser amount is ignored.
4. Payments adapter creates gateway authority using official current Zarinpal docs.
5. Callback is not proof of payment. Server verifies with gateway; lock/transaction updates payment + appointment once.
6. Unique authority/idempotency protects retries; outbox event sends confirmation.
7. Expired pending holds are released by scheduled worker.
8. Refund is manual in phase 1 unless a later ADR explicitly adds automated refunds.

## 3. Notifications
Modules enqueue a safe template key and minimal parameters to outbox; dispatcher selects channels according to explicit consent and criticality. Telegram goes through a separately configured relay when needed. SMS is provider-adapted. Retry transient failures with backoff and dedupe keys. Never include client names or sensitive case details.

## 4. Persian calendar
Read yearly curated `data/calendar/<year>.json`; never invent holidays. Render 12 Jalali months, Saturday-first, with separate day detail. If year's file is missing, show explicit warning and keep calendar functional.

## 5. RSS
Fetch only registered HTTPS feed URLs with timeout, size caps, conditional headers, SSRF protections and dedupe. Store title + short excerpt + source URL. News is private to lawyer panel.

## 6. Ask AI
Lawyer selects fields/files and writes question. Build bounded text, anonymize known parties and patterns, show preview + warning, require explicit confirmation, copy to clipboard and open chatgpt.com. No AI API, no server outbound request, no prompt text persistence.

## 7. Article workflow (optional)
Human-written/imported draft → similarity check → lawyer approval → publish. Feature disabled by default. Cross-install comparison, if ever used, belongs in a separately governed corpus/tool, never cross-install case data.
