# Phase 1–3 deployment: backup, restore and rollback

## Secret separation

- Generate `DJANGO_SECRET_KEY` and the 32-byte TOTP AES key independently with a cryptographically secure random generator.
- Generate an independent 32-byte Archive KEK for each keyring version. Configure `ARCHIVE_ENCRYPTION_KEYS` as a JSON object of Base64 keys and `ARCHIVE_ACTIVE_KEY_VERSION` as the active decimal version.
- Store all secrets in the deployment secret manager or a permission-restricted secret file outside the repository. Never place key values in Git, command arguments, shell history, logs or backup manifests. Production startup rejects missing Archive keys and material reused from Django or TOTP.
- Production startup rejects missing/invalid TOTP keyrings and AES material reused from `DJANGO_SECRET_KEY`. Keep every key version needed by existing `TotpDevice.key_version` values available.

## SQLite backup and restore test

Do not treat copying only the `.sqlite3` file while the application is writing as a verified backup. SQLite WAL state may still be in the `-wal` file.

1. Schedule a maintenance window and stop web workers and scheduled commands that can write to the database.
2. Create a consistent SQLite backup using SQLite's online backup API (for example, the SQLite CLI `.backup` command). Keep it encrypted and offsite. Include the complete private Archive ciphertext filesystem in the same recovery point. Preserve matching `DJANGO_SECRET_KEY`, TOTP keyring versions, Archive KEK versions, and configured provider secrets in the deployment secret manager or a separately encrypted offsite secret backup; never place key values in the database backup or its manifest. Record only non-secret version identifiers so the database, ciphertext and secrets can be paired.
3. Restore the database, filesystem and matching secrets into an isolated, access-restricted location. Run `PRAGMA integrity_check` against the restored database. Point the application at that copy and configure the complete corresponding secret set and keyring.
4. Run the relevant key-rotation verification command(s) on the isolated copy with matching keyrings. Rotation commands decrypt/authenticate records and report counts only; they do not display secret values or verify the existence/restorability of a backup.
5. Retain the restore-test result and backup identifier in the deployment record, not in application logs. Repeat a restore test periodically and after key rotation.

The `--backup-verified` switch is only an explicit operator attestation. The command cannot determine whether a backup exists, is encrypted, contains the matching keyring, or can be restored.

## TOTP key rotation

1. Create and restore-test a paired database/keyring backup as described above.
2. Add the new independently generated version to `TOTP_ENCRYPTION_KEYS`, retain every old version, and set `TOTP_ACTIVE_KEY_VERSION` to the new version.
3. During a maintenance window, run `python manage.py rotate_totp_key --backup-verified`. The command updates all TOTP rows in one database transaction, checks each decrypted/re-encrypted value, verifies no old-version rows remain, and prints counts only.
4. A process failure before transaction commit leaves the old rows intact; a failure after commit leaves the complete new version in place. The command is safe to rerun with the same active version. Keep all old keys until a new paired backup has been created and restore-tested.
5. Remove an old key from the secret store only through a separate, reviewed operator action after the post-rotation restore test and confirmation that no row uses that version. The command never deletes keys.

## Application rollback and recovery

`accounts.0004_prevent_totp_security_state_downgrade` is intentionally irreversible. Do not use `migrate accounts 0003` or otherwise reverse the migration: doing so would remove both `key_version` and `last_accepted_timestep`.

To roll back application code, stop writers and restore the complete database snapshot and matching keyring from before the application upgrade. Do not combine a database from one backup generation with keys from another. Validate the restored database and TOTP decryption on the isolated copy before routing traffic to it. Preserve the failed deployment's database and keys for investigation; do not reset TOTP devices or delete encrypted values as a recovery shortcut.

No user-data backup is created by local development or by the key-rotation command.

## Phase 2 private Archive storage and KEK rotation

`config.settings.production` requires `ARCHIVE_STORAGE_ROOT` to resolve outside the application tree and requires an Archive keyring. Configure the storage root as an absolute private data directory (for example `/srv/lawyer-private/archive`) with ownership restricted to the application service account and permissions such as `0700`. Do not place it under the repository, `STATIC_ROOT`, a public media directory or any web-server alias.

The approved format is `LAWARC01` v1. The storage layer encrypts each file version with an independent DEK using AES-256-GCM and wraps that DEK with AES-256-GCM under the independent, versioned Archive KEK. Each wrap uses a fresh 12-byte nonce, 16-byte tag and the canonical AAD in `docs/ARCHIVE_FORMAT_PROPOSAL.md`. The TOTP keyring is separate. Ciphertext is written under an opaque UUID-derived name; downloads authenticate the complete container into private staging before a response begins. Do not create a development backup or copy real client files into development.

Migration `archive.0003_archive_encrypted_versions` is reversible only while no encrypted/pending version or current-version pointer exists. `archive.0004_archive_gcm_dek_envelopes` adds a wrap-format marker and labels previously stored AES-KW envelopes as legacy without changing ciphertext or key material. Its reverse is blocked once any AES-GCM envelope exists. Do not downgrade either migration with live Archive data; restore a compatible paired database, ciphertext and keyring backup instead.

Lawyer-only web uploads use the existing encrypted Archive-version service. Configure `ARCHIVE_STORAGE_ROOT` as an absolute private directory outside the application tree, `STATIC_ROOT`, public media and all web-server aliases; restrict ownership to the application account (for example `0700`). Django creates `staging/uploads` beneath this root for random-name temporary plaintext files and removes them on request close or interruption; stale files are cleaned at application startup. Do not mount or expose this staging directory. Set the reverse proxy's request-body limit close to the application limit of 100 MiB plus multipart overhead and use a bounded request timeout; the Django handler independently stops a file stream that exceeds 104,857,600 bytes.

The allowlist is PDF, JPEG, PNG and DOCX only. The handler accepts one `file` part and ignores browser MIME for type detection. Validation uses server-side signatures, basic PDF header/xref/EOF/`/Encrypt` marker checks, lightweight JPEG/PNG markers, and bounded DOCX central-directory metadata. It does not decode images, extract/decompress DOCX entries, verify DOCX CRC/XML, run malware scanning, preview, OCR, convert or execute uploaded content. These checks are deliberately not complete structural validation: they may not detect every encrypted or malformed PDF/DOCX. There is no parser sandbox because Phase 2 performs no content-processing operation; do not describe the lightweight receive/validation path as a sandbox or as proof of file safety.

Before KEK rotation:

1. Apply migrations through `archive.0004_archive_gcm_dek_envelopes`. Stop or quiesce application writers and take a consistent encrypted SQLite backup plus the complete ciphertext tree and matching keyring.
2. Restore that exact set into an isolated location; run `PRAGMA integrity_check`, verify key versions and authenticate/decrypt every ready Archive version. Record the backup identifier and test result outside application logs.
3. Add the new independently generated KEK to `ARCHIVE_ENCRYPTION_KEYS`, retain every old KEK, and set `ARCHIVE_ACTIVE_KEY_VERSION` to the new version.
4. Run `python manage.py rotate_archive_key --backup-verified`. The flag is only an operator attestation; the command does not inspect a backup or treat the flag as proof. It verifies all ready ciphertext and atomically re-wraps each DEK with AES-256-GCM in a separate SQLite transaction, converting legacy AES-KW envelopes as well. It never rewrites ciphertext or deletes keys.
5. If the command stops partway, keep all old and new KEKs configured and rerun it. Mixed KEK/envelope versions remain readable. To reverse a completed or partial rotation, set the active version to the required KEK while retaining every needed key and rerun the command; ciphertext is unchanged.
6. Create a post-rotation database/ciphertext/keyring backup and restore-test it, including authentication/decryption of every ready version. A successful command or `--backup-verified` flag does not establish that current files or backups are recoverable without an old key.
7. An old KEK may be removed only after independently proving that every dependent file and every retained dependent backup can be restored without it, and after separate independent approval. Keep it while any retained backup still needs it. No application command removes or approves removal of keys.

`reconcile_archive_versions` verifies complete pending ciphertext left after an interrupted request and finalizes it without replacing a newer version. Incomplete pending entries remain unexposed and are not automatically deleted. Review them operationally; do not remove ciphertext, rows, keys or backups as an automatic cleanup action.

The application enforces a 100 MiB per-file upload limit and bounded DOCX central-directory entry/count metadata; it does not enforce CPU or parser-memory limits because it does not decompress or parse document content. `ARCHIVE_STAGING_QUOTA_BYTES` applies to the existing private verified-download staging checks, not a system-wide upload-disk quota. Ensure the private filesystem has adequate free space and monitor it operationally. No real backup is created by local development or by any rotation command.

## Phase 3 manual deadlines

Phase 3 adds only SQLite-backed Deadline and DeadlineAuditEvent tables; it adds no external service, worker, cron/systemd timer, or new secret. Apply the normal Django migrations during deployment and include these rows in the same consistent SQLite backup/restore point as the rest of the application.

Set `SITE_TIME_ZONE` to the installation's intended local timezone (default `Asia/Tehran`). Deadline forms accept Jalali calendar dates and local time; the application stores timezone-aware datetimes in UTC. No legal-date calculation, holiday calendar, reminder scheduling, or notification delivery is performed.
