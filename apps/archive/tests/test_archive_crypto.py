import base64
import io
import json
import uuid

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings
from cryptography.hazmat.primitives.keywrap import aes_key_wrap

from apps.archive.crypto import (
    CHUNK_SIZE,
    DEK_WRAP_AES_256_GCM,
    HEADER_SIZE,
    LEGACY_DEK_WRAP_AES_KW,
    MAX_PLAINTEXT_BYTES,
    ArchiveIntegrityError,
    decrypt_stream,
    encrypt_stream,
    rewrap_data_key,
    unwrap_data_key,
    validate_archive_keyring,
)


_KEY_ONE = base64.b64encode(b"\x11" * 32).decode("ascii")
_KEY_TWO = base64.b64encode(b"\x22" * 32).decode("ascii")
_SECRET = "archive-test-django-secret"
_UUID = uuid.UUID("11111111-2222-4333-8444-555555555555")


class _RepeatedReader:
    def __init__(self, total_size):
        self.total_size = total_size
        self.position = 0

    def seek(self, offset, _whence=0):
        if offset != 0:
            raise OSError("Only rewind is supported.")
        self.position = 0

    def read(self, size=-1):
        remaining = self.total_size - self.position
        if remaining <= 0:
            return b""
        length = min(size, remaining)
        self.position += length
        return b"\x00" * length


class _CountingWriter:
    def __init__(self):
        self.count = 0

    def write(self, data):
        self.count += len(data)
        return len(data)


@override_settings(
    ARCHIVE_ENCRYPTION_KEYS=json.dumps({"1": _KEY_ONE, "2": _KEY_TWO}),
    ARCHIVE_ACTIVE_KEY_VERSION="1",
    SECRET_KEY=_SECRET,
    TOTP_ENCRYPTION_KEYS="",
    TOTP_ENCRYPTION_KEY="",
)
class ArchiveCryptoTests(SimpleTestCase):
    def _encrypt(
        self,
        plaintext,
        *,
        document_id=None,
        version_id=None,
        original_name="document.bin",
        detected_mime="application/octet-stream",
    ):
        document_id = document_id or _UUID
        version_id = version_id or uuid.uuid4()
        encrypted = io.BytesIO()
        metadata = encrypt_stream(
            io.BytesIO(plaintext),
            encrypted,
            document_id=document_id,
            version_id=version_id,
            plaintext_size=len(plaintext),
            original_name=original_name,
            detected_mime=detected_mime,
        )
        return encrypted.getvalue(), metadata, document_id, version_id

    def _decrypt(
        self,
        ciphertext,
        metadata,
        document_id,
        version_id,
        *,
        original_name="document.bin",
        detected_mime="application/octet-stream",
    ):
        plaintext = io.BytesIO()
        result = decrypt_stream(
            io.BytesIO(ciphertext),
            plaintext,
            document_id=document_id,
            version_id=version_id,
            wrapped_dek=metadata["wrapped_dek"],
            key_version=metadata["key_version"],
            key_wrap_version=metadata["key_wrap_version"],
            expected_size=metadata["file_size"],
            expected_sha256=metadata["sha256"],
            original_name=original_name,
            detected_mime=detected_mime,
        )
        return plaintext.getvalue(), result

    def test_empty_and_chunk_boundary_files_round_trip(self):
        for value in (b"", b"x" * (CHUNK_SIZE + 19)):
            with self.subTest(size=len(value)):
                encrypted, metadata, document_id, version_id = self._encrypt(value)
                recovered, result = self._decrypt(
                    encrypted,
                    metadata,
                    document_id,
                    version_id,
                )
                self.assertEqual(recovered, value)
                self.assertEqual(result["sha256"], metadata["sha256"])
                self.assertEqual(encrypted[:8], b"LAWARC01")
                self.assertEqual(HEADER_SIZE, 34)

    def test_corruption_truncation_trailing_bytes_and_wrong_identity_fail_closed(self):
        plaintext = b"a" * (2 * CHUNK_SIZE)
        encrypted, metadata, document_id, version_id = self._encrypt(plaintext)

        corruptions = []
        changed_chunk = bytearray(encrypted)
        changed_chunk[HEADER_SIZE + 5] ^= 0x40
        corruptions.append(bytes(changed_chunk))

        changed_manifest_tag = bytearray(encrypted)
        changed_manifest_tag[-1] ^= 0x01
        corruptions.append(bytes(changed_manifest_tag))
        corruptions.extend((encrypted[:-1], encrypted + b"x"))

        first_chunk_end = HEADER_SIZE + CHUNK_SIZE + 16
        second_chunk_end = first_chunk_end + CHUNK_SIZE + 16
        swapped = (
            encrypted[:HEADER_SIZE]
            + encrypted[first_chunk_end:second_chunk_end]
            + encrypted[HEADER_SIZE:first_chunk_end]
            + encrypted[second_chunk_end:]
        )
        corruptions.append(swapped)
        repeated = (
            encrypted[:HEADER_SIZE]
            + encrypted[HEADER_SIZE:first_chunk_end]
            + encrypted[HEADER_SIZE:first_chunk_end]
            + encrypted[second_chunk_end:]
        )
        corruptions.append(repeated)

        for corrupted in corruptions:
            with self.subTest(length=len(corrupted)):
                with self.assertRaises(ArchiveIntegrityError):
                    self._decrypt(corrupted, metadata, document_id, version_id)

        with self.assertRaises(ArchiveIntegrityError):
            self._decrypt(
                encrypted,
                metadata,
                uuid.uuid4(),
                version_id,
            )

    def test_file_name_and_mime_are_authenticated_metadata(self):
        encrypted, metadata, document_id, version_id = self._encrypt(
            b"metadata binding",
            original_name="case.pdf",
            detected_mime="application/pdf",
        )
        with self.assertRaises(ArchiveIntegrityError):
            self._decrypt(
                encrypted,
                metadata,
                document_id,
                version_id,
                original_name="renamed.pdf",
                detected_mime="application/pdf",
            )
        with self.assertRaises(ArchiveIntegrityError):
            self._decrypt(
                encrypted,
                metadata,
                document_id,
                version_id,
                original_name="case.pdf",
                detected_mime="image/png",
            )

    def test_key_rotation_rewraps_dek_without_reencrypting_content(self):
        plaintext = b"rotate-key-content"
        encrypted, metadata, document_id, version_id = self._encrypt(plaintext)
        wrapped, new_version, _data_key, wrap_version = rewrap_data_key(
            metadata["wrapped_dek"],
            metadata["key_version"],
            2,
            document_id=document_id,
            version_id=version_id,
            key_wrap_version=metadata["key_wrap_version"],
        )
        metadata["wrapped_dek"] = wrapped
        metadata["key_version"] = new_version
        metadata["key_wrap_version"] = wrap_version

        with override_settings(ARCHIVE_ACTIVE_KEY_VERSION="2"):
            recovered, _result = self._decrypt(
                encrypted,
                metadata,
                document_id,
                version_id,
            )

        self.assertEqual(recovered, plaintext)
        self.assertEqual(new_version, 2)
        self.assertEqual(wrap_version, DEK_WRAP_AES_256_GCM)

    def test_dek_gcm_envelope_authenticates_context_nonce_and_tag(self):
        encrypted, metadata, document_id, version_id = self._encrypt(b"envelope")
        del encrypted
        envelope = metadata["wrapped_dek"]
        self.assertEqual(metadata["key_wrap_version"], DEK_WRAP_AES_256_GCM)
        self.assertEqual(len(envelope), 12 + 32 + 16)

        with self.assertRaises(ArchiveIntegrityError):
            unwrap_data_key(
                envelope,
                metadata["key_version"],
                document_id=uuid.uuid4(),
                version_id=version_id,
                key_wrap_version=metadata["key_wrap_version"],
            )
        with self.assertRaises(ArchiveIntegrityError):
            unwrap_data_key(
                envelope,
                metadata["key_version"],
                document_id=document_id,
                version_id=uuid.uuid4(),
                key_wrap_version=metadata["key_wrap_version"],
            )

        corrupted = envelope[:-1] + bytes([envelope[-1] ^ 1])
        with self.assertRaises(ArchiveIntegrityError):
            unwrap_data_key(
                corrupted,
                metadata["key_version"],
                document_id=document_id,
                version_id=version_id,
                key_wrap_version=metadata["key_wrap_version"],
            )

    def test_legacy_kw_envelope_can_be_migrated_to_gcm_without_changing_file(self):
        plaintext = b"legacy-envelope-content"
        encrypted, metadata, document_id, version_id = self._encrypt(plaintext)
        data_key = unwrap_data_key(
            metadata["wrapped_dek"],
            metadata["key_version"],
            document_id=document_id,
            version_id=version_id,
            key_wrap_version=metadata["key_wrap_version"],
        )
        metadata["wrapped_dek"] = aes_key_wrap(
            base64.b64decode(_KEY_ONE),
            data_key,
        )
        metadata["key_wrap_version"] = LEGACY_DEK_WRAP_AES_KW

        wrapped, key_version, _data_key, wrap_version = rewrap_data_key(
            metadata["wrapped_dek"],
            metadata["key_version"],
            document_id=document_id,
            version_id=version_id,
            key_wrap_version=metadata["key_wrap_version"],
        )
        metadata["wrapped_dek"] = wrapped
        metadata["key_version"] = key_version
        metadata["key_wrap_version"] = wrap_version

        recovered, _result = self._decrypt(
            encrypted,
            metadata,
            document_id,
            version_id,
        )
        self.assertEqual(recovered, plaintext)
        self.assertEqual(wrap_version, DEK_WRAP_AES_256_GCM)
        self.assertEqual(len(wrapped), 60)

    def test_key_material_must_not_alias_django_or_totp_keys(self):
        with self.assertRaises(ImproperlyConfigured):
            validate_archive_keyring(
                keyring=json.dumps({"1": _KEY_ONE}),
                active_version="1",
                django_secret_key=_SECRET,
                totp_keyring=json.dumps({"1": _KEY_ONE}),
                totp_legacy_key="",
            )

        same_secret = base64.b64encode(b"\x33" * 32).decode("ascii")
        with self.assertRaises(ImproperlyConfigured):
            validate_archive_keyring(
                keyring=json.dumps({"1": same_secret}),
                active_version="1",
                django_secret_key=same_secret,
                totp_keyring="",
                totp_legacy_key="",
            )

    def test_exact_100_mib_limit_is_encodable_and_next_byte_is_rejected(self):
        destination = _CountingWriter()
        metadata = encrypt_stream(
            _RepeatedReader(MAX_PLAINTEXT_BYTES),
            destination,
            document_id=_UUID,
            version_id=uuid.uuid4(),
            plaintext_size=MAX_PLAINTEXT_BYTES,
        )
        self.assertEqual(metadata["file_size"], MAX_PLAINTEXT_BYTES)
        self.assertEqual(
            destination.count,
            HEADER_SIZE
            + MAX_PLAINTEXT_BYTES
            + ((MAX_PLAINTEXT_BYTES // CHUNK_SIZE) * 16)
            + 48,
        )
        with self.assertRaises(ValueError):
            encrypt_stream(
                io.BytesIO(b""),
                io.BytesIO(),
                document_id=_UUID,
                version_id=uuid.uuid4(),
                plaintext_size=MAX_PLAINTEXT_BYTES + 1,
            )
