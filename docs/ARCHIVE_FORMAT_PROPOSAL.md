# Archive encrypted-file format

**Status: APPROVED FOR PHASE 2 implementation.** This specification fixes the v1
container and the owner-approved Archive KEK contract. The former 34-byte header
and 70-byte manifest notes were drafts; the manifest is now 48 bytes.

## V1 container

All integers are unsigned big-endian unless noted. The byte stream is:

1. A fixed 34-byte header.
2. `chunk_count` encrypted chunk records in ascending index order.
3. One fixed 48-byte encrypted manifest.

The eight-byte magic is exactly `LAWARC01` (ASCII bytes `4c 41 57 41 52 43 30
31`). `LAWARC\r\n` is a different byte sequence and is not accepted.

The header layout is `>8sBBIQI8s`:

| Offset | Size | Field | V1 value / meaning |
|---:|---:|---|---|
| 0 | 8 | magic | `LAWARC01` |
| 8 | 1 | format version | `1` |
| 9 | 1 | flags | `0`; any other value is rejected |
| 10 | 4 | chunk size | `1,048,576` bytes |
| 14 | 8 | plaintext size | `0` through `104,857,600` bytes |
| 22 | 4 | chunk count | `ceil(plaintext_size / chunk_size)` |
| 26 | 8 | nonce prefix | fresh random bytes for this DEK |

Format v1 does not compress data. A chunk record is `ciphertext || 16-byte GCM
tag`; no explicit length field is needed because the authenticated header,
chunk size, plaintext size and index determine each record's exact length. All
non-final chunks are exactly 1 MiB of plaintext; the final chunk contains the
remaining bytes. There are at most 100 chunks.

The final 48-byte manifest is AES-GCM encryption of the 32-byte SHA-256 digest
of the complete plaintext followed by its 16-byte authentication tag. The
plaintext digest is checked after every chunk has authenticated. The total
container length must equal:

`34 + plaintext_size + (16 * chunk_count) + 48`

Any truncation, extra bytes, unknown flags/version, invalid count/size
relationship, invalid tag, invalid digest or non-exact length fails closed.
Chunks are authenticated with their ordinal index, so reordering or repeating a
chunk fails authentication.

Zero-byte plaintext is supported by the container: `chunk_count` is zero and
the authenticated manifest contains `SHA256(b"")`. This does not make an empty
PDF, DOCX or image a valid upload; the format/container rule and each document
type's parser rule are separate.

## AES-GCM, DEK envelope and key rotation

- Each `DocumentVersion` receives a fresh 32-byte random DEK. AES-256-GCM
  encrypts each chunk and the manifest. Each GCM tag is appended by the
  cryptography library to that record.
- A fresh eight-byte random nonce prefix is stored in the header. The 12-byte
  nonce is `nonce_prefix || uint32_be(record_index)`: index `0` is the
  manifest; data chunks use indices `1..chunk_count`. A DEK is used for exactly
  one container version; a partial write is never resumed by re-encrypting with
  that DEK. A retry creates a new version and DEK.
- The versioned 32-byte KEK comes from `ARCHIVE_ENCRYPTION_KEYS`, a JSON object
  mapping positive decimal versions (`1..32767`) to Base64-encoded keys.
  `ARCHIVE_ACTIVE_KEY_VERSION` selects the KEK for new DEKs. The Archive KEK is
  independent of `DJANGO_SECRET_KEY` and the TOTP keyring; startup rejects
  repeated material.
- New DEKs are wrapped with AES-256-GCM under the versioned Archive KEK. Each
  wrap uses a fresh random 12-byte nonce. The stored envelope is exactly
  `nonce[12] || ciphertext[32] || tag[16]` (60 bytes); the GCM API's final
  16 bytes are the authentication tag. `DocumentVersion.key_version` selects
  the KEK and `DocumentVersion.key_wrap_version` selects the envelope format.
- The exact DEK-wrap AAD is the byte concatenation:

  `b"LAWARC01\x00DEK-WRAP\x00" || uint8be(key_wrap_version) || uint16be(key_version) || document_uuid[16] || version_uuid[16]`

  UUIDs use raw RFC 4122/network-order bytes (`UUID.bytes`). The key-wrap
  version is the one-byte integer `2`; the KEK version is a two-byte unsigned
  big-endian integer. This binds the envelope to its algorithm, KEK version,
  document and immutable version. Any context substitution or tag change
  fails authentication. The KEK is separate from both the per-version DEK and
  the TOTP keyring.
- `DocumentVersion.key_version`, `DocumentVersion.key_wrap_version` and
  `DocumentVersion.wrapped_dek` are stored outside the file container in
  SQLite. They are required alongside the ciphertext and matching secret
  keyring for restore; a ciphertext file alone is intentionally insufficient.
- Compatibility only: the previous implementation wrote 40-byte RFC 3394
  AES-KW envelopes, now identified as `key_wrap_version=1`. The incremental
  migration marks existing wrapped rows as legacy without changing their
  ciphertext or keys. They can be read only to verify and re-wrap them into
  version-2 AES-256-GCM envelopes. New writes never use AES-KW. Run the
  rotation command with the required old KEKs configured to migrate all ready
  envelopes; do not remove any KEK as part of this migration.
- KEK rotation verifies and decrypts every ready version, then re-wraps the DEK
  with AES-256-GCM and updates only the version's envelope, envelope version
  and KEK version. Ciphertext is not rewritten. Each row update is atomic and
  resumable; after a crash, some rows may use the old KEK/envelope and others
  the new ones. Keep all required KEKs configured and rerun the command. No
  command deletes keys. `--backup-verified` is an operator attestation, not
  evidence that any backup exists or can be restored.
- An old KEK may be removed only after independently proving that every
  dependent file and every retained dependent backup can be restored without
  it, and after separate independent approval. The application cannot prove
  backup completeness or grant that approval; no command removes old keys.

## Canonical AAD and integrity

UUIDs are the 16 raw RFC 4122/network-order bytes (`UUID.bytes`), not textual
UUIDs. Filename encoding is the exact stored UTF-8 byte sequence; MIME is
strict ASCII. Each string length is an unsigned 16-bit big-endian byte count.

Manifest AAD is the byte concatenation:

`b"LAWARC01\x00MANIFEST\x00" || document_uuid[16] || version_uuid[16] || header[34] || u16be(name_bytes_length) || name_utf8 || u16be(mime_bytes_length) || mime_ascii`

Chunk `i` AAD is:

`b"LAWARC01\x00CHUNK\x00" || document_uuid[16] || version_uuid[16] || header[34] || u16be(name_bytes_length) || name_utf8 || u16be(mime_bytes_length) || mime_ascii || u32be(i) || u32be(chunk_plaintext_length)`

The manifest and every chunk therefore bind the bytes to the exact document,
version, header, stored original name and detected MIME. The DEK-wrap AAD is separate from the container AAD. Re-wrapping changes only
the DEK envelope and its database version fields; the file's ciphertext,
manifest and container AAD remain unchanged.

Downloads decrypt into a mode-0600 private staging file, authenticate every
chunk and the final digest, and only then return a response. On any failure the
staging plaintext is removed and no response body is started. The encrypted
file is stored under an opaque UUID-derived name outside the web/static roots.
The database, ciphertext and matching keyring are one recovery set.

## Phase 2 upload validation and accepted limitations

The lawyer-only web route now receives one `file` multipart part, caps its
stream at 104,857,600 bytes, and writes it under a random name to private
`ARCHIVE_STORAGE_ROOT/staging/uploads`. The temporary file is mode `0600` on
POSIX and is removed when the request closes or is interrupted; startup cleanup
removes abandoned partial files. Accepted bytes then pass to the existing
`LAWARC01` encryption and immutable-version service. No storage path or final
filename is derived from client input. Client upload remains unavailable.

The allowlist is exactly `.pdf`, `.jpg`, `.jpeg`, `.png` and `.docx`; GIF,
DOCM, ZIP, SVG, HTML, scripts, executables and every other extension are
rejected. Browser-supplied MIME is ignored. The server derives MIME from the
extension plus bounded file signatures/basic container checks and rejects a
mismatch or empty/oversized file.

Validation is intentionally lightweight, not complete structural validation:

- PDF: check a `%PDF-x.y` header, basic `startxref` and xref-target shape,
  `%%EOF` with only trailing whitespace, and scan for the common raw
  `/Encrypt` marker. Detected encrypted PDFs and files missing these markers
  are rejected. This does not parse the PDF or guarantee detection of every
  encrypted, malformed or incomplete PDF.
- JPEG: check the leading JPEG signature and trailing EOI marker. PNG: check
  the PNG signature, basic IHDR dimensions/CRC and IEND marker. Neither format
  is decoded or fully verified.
- DOCX: inspect a bounded ZIP central directory for entry count, required
  member names, unsafe paths, encryption flags and known VBA payload names.
  Do not extract/decompress entries, parse XML, execute embedded content or
  verify every local member/CRC. This is not a guarantee of complete DOCX
  validity or detection of all encrypted/active content.

There is no OCR, preview, conversion, malware scan or content extraction in
Phase 2. Since this path only streams, checks bounded markers/metadata and
encrypts, an OS parser sandbox is not a prerequisite for this receive-and-store
scope; the Django process still handles request bytes and lightweight
container metadata, so this must not be called a sandbox. Full content
processing requires new scope and a separate security decision. ADR-017 records
the owner's approval of these limitations and supersedes ADR-016's requirement
for complete parser-based PDF rejection. The existing `LAWARC01` format,
keys, ciphertexts, versions and migrations are unchanged.

## Dependencies and verification status

| Package | Lock version | Installed metadata `Requires-Python` | Python 3.12 classifier | Security-advisory review |
|---|---:|---|---|---|
| `cryptography` | 50.0.2 | `>=3.8` | Present | No known advisories in the audited lock |
| `pypdf` | 7.2.0 | `>=3.10` | Present | No known advisories; used for PDF test fixtures, not runtime validation |
| `Pillow` | 13.0.0 | `>=3.11` | Present | No known advisories; used for image test fixtures, not runtime validation |
| `jdatetime` | 6.1.1 | `>=3.9` | Present | No known advisories in the audited lock |

`jdatetime` pulls `jalali-core==1.0.0` (`Requires-Python >=3.8`; Python 3.12
classifier present). `defusedxml` is not a requirement because DOCX XML is not
parsed. `pypdf` and Pillow remain because the existing tests generate encrypted
PDF and real image fixtures; neither is imported by the runtime upload
validator.

The universal `requirements.lock.txt` pins runtime and test dependencies and
includes hashes; CI installs it with `--require-hashes`. The previous
`cryptography==46.0.7` environment had known advisories, including an upstream
OpenSSL issue; the supported range was moved to `>=50,<51` and the lock resolves
`50.0.2`. `pip-audit 2.10.1` found no known vulnerabilities in either the
updated environment or the lock on 2026-11-27. The environment's installer was
updated to `pip==26.2.0`; pip is a CI/local installation tool, not an
application dependency. This point-in-time audit is not a guarantee against
future advisories.
