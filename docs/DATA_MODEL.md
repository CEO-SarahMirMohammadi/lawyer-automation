# Logical data ownership

This is an ownership map, not a mandate to create every field immediately. Implement per phase and module. UUID primary keys; UTC timestamps; avoid cross-app foreign keys where a service contract is safer.

- accounts: User (normalized authentication mobile, role, password hash and account status only), OTPChallenge (hashed code, expiry, attempts, consumed), OTPRequestAttempt (keyed source-IP hash for short-window throttling), TOTP device (AES-256-GCM encrypted secret, key version, last accepted TOTP time-step), RecoveryCode (hashed, conditionally consumed once) and LoginAttempt.
- clients: ClientProfile (client name and contact email). A lawyer may pre-register a profile with a temporary normalized registration mobile; that value is cleared after OTP-verified account linking. New clients' personal/contact data is stored only in this module.
- cases: Case (required FK to ClientProfile, no duplicate identity fields and no lawyer/tenant owner FK), CaseListValue, CaseNote, CaseEvent, CaseStatusHistory and CaseAuditEvent.
- archive: Document (required FK to Case; no client or lawyer ownership FK; nullable current-version pointer), DocumentVersion, TrashEntry and AccessAudit. Each version stores an opaque storage UUID, state, SHA-256, file-format version, KEK version, key-wrap format version and AES-256-GCM-wrapped DEK. Existing AES-KW envelopes are marked legacy by the additive migration and are converted by the rotation command; new writes use only GCM. Ciphertext is outside the database and web root; only `ready` versions with a verified current pointer can be downloaded. Lawyer-only uploads are bounded to 100 MiB and use private staging plus lightweight signature/container checks; they do not provide full document parsing or sandboxing.
- deadlines (Phase 3): `Deadline` has a required Case FK, title/description, aware `due_at`, Pending/Completed/Cancelled status, priority, creator/editor UUIDs, timestamps, and nullable `deleted_at`; `DeadlineAuditEvent` records actor, action, changed field names, and time. No duplicate ClientProfile FK is stored. Rule, reminder, OCR-suggestion and outbox models are not implemented.
- booking: AvailabilityRule, BlockedPeriod, Appointment, BookingOutbox. Appointment statuses include PendingPayment, Confirmed, Cancelled, Completed, NoShow; Source label.
- payments: Payment, unique Authority, idempotency key, amount integer IRR, status and minimal gateway response. Never store PAN/CVV.
- calendar: no duplicate case/booking data; read-only CalendarItem projection assembled through source interfaces. Annual holiday JSON files are curated inputs.
- notifications: Preference/Consent, LinkCode, NotificationOutbox, DeliveryAttempt. No sensitive case details in message body.
- ocr: OcrJob, ExtractedPageText, OcrSuggestionState.
- search: FTS5 virtual index and optional cached TF-IDF vectors.
- legal_news: FeedSource, NewsItem (title, short excerpt, canonical URL, published/fetched timestamps).
- ask_ai: append-only audit metadata only; never store the generated prompt text.
- articles (optional): Article, Approval, SimilarityCheck; no case/client data in corpus.
- platform: IntegrationOutbox, JobLease/JobRun, SiteProfile, SystemHealth snapshots.

Do not add tenant_id: each installation is already isolated. Client ownership still must be checked on every query and command.

The `accounts.User` to `clients.ClientProfile` one-to-one reference is intentional: it binds an authenticated client identity to the profile while keeping profile fields owned by the Clients module. Account services call the Clients application service for profile creation/linking; they do not write the Clients ORM model directly. The Clients service validates the account through the Accounts identity selector (active `CLIENT` role and matching normalized registration mobile) before it creates or links a profile.

Each deployment has one Primary Lawyer. Case responsibility derives from that deployment boundary; no `responsible_lawyer_id` or `tenant_id` is stored on Case or Document. Case's required ClientProfile relationship and Document's required Case relationship are the approved path for client data ownership. A future multi-lawyer installation requires a separately approved model.

`Document.visibility` defaults to `LAWYER_PRIVATE`. Only an authorized lawyer action may set `CLIENT_VISIBLE`; visibility changes are audited. Missing or invalid classification is private for client queries. The approved `LAWARC01` v1 container, canonical AAD, chunk framing and Archive KEK envelope are specified in `docs/ARCHIVE_FORMAT_PROPOSAL.md`. The nullable current-version pointer is changed atomically after encrypted content is durably stored and verified. Existing metadata-only versions remain metadata-only; no migration invents ciphertext or a key envelope for them.
