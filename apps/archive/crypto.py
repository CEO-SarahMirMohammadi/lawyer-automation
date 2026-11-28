import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import struct
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.keywrap import (
    InvalidUnwrap,
    aes_key_unwrap,
)
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


MAGIC = b"LAWARC01"
FORMAT_VERSION = 1
CHUNK_SIZE = 1024 * 1024
MAX_PLAINTEXT_BYTES = 100 * 1024 * 1024
HEADER = struct.Struct(">8sBBIQI8s")
HEADER_SIZE = HEADER.size
MANIFEST_SIZE = 48
_MANIFEST_DOMAIN = b"LAWARC01\x00MANIFEST\x00"
_CHUNK_DOMAIN = b"LAWARC01\x00CHUNK\x00"
_DEK_WRAP_DOMAIN = b"LAWARC01\x00DEK-WRAP\x00"
_KEY_VERSION_PATTERN = re.compile(r"[1-9][0-9]{0,4}\Z")
LEGACY_DEK_WRAP_AES_KW = 1
DEK_WRAP_AES_256_GCM = 2
DEK_WRAP_NONCE_SIZE = 12
DEK_WRAP_TAG_SIZE = 16
DEK_WRAP_ENVELOPE_SIZE = DEK_WRAP_NONCE_SIZE + 32 + DEK_WRAP_TAG_SIZE


class ArchiveKeyUnavailable(Exception):
    pass


class ArchiveIntegrityError(Exception):
    pass


def _decode_key(value):
    if not isinstance(value, str) or not value:
        raise ImproperlyConfigured("Archive keys must be Base64 strings.")
    try:
        key = base64.b64decode(
            value.encode("ascii"),
            altchars=b"-_",
            validate=True,
        )
    except (UnicodeEncodeError, binascii.Error, ValueError) as error:
        raise ImproperlyConfigured(
            "Archive keys must be URL-safe Base64 encodings of 32 random bytes."
        ) from error
    if len(key) != 32:
        raise ImproperlyConfigured(
            "Each Archive key must decode to exactly 32 bytes."
        )
    return key


def _decode_optional_material(value):
    if not value:
        return set()
    material = {value.encode("utf-8")}
    try:
        decoded = base64.b64decode(
            value.encode("ascii"),
            altchars=b"-_",
            validate=True,
        )
    except (UnicodeEncodeError, binascii.Error, ValueError):
        decoded = None
    if decoded is not None and len(decoded) == 32:
        material.add(decoded)
    return material


def _totp_key_material(raw_keyring, legacy_key):
    values = []
    if raw_keyring:
        try:
            configured = json.loads(raw_keyring)
        except (TypeError, json.JSONDecodeError):
            configured = {}
        if isinstance(configured, dict):
            values.extend(configured.values())
    if legacy_key:
        values.append(legacy_key)
    materials = set()
    for value in values:
        if isinstance(value, str):
            try:
                decoded = _decode_key(value)
            except ImproperlyConfigured:
                continue
            materials.add(decoded)
    return materials


def _configured_keyring(
    raw_keyring=None,
    active_version=None,
    django_secret_key=None,
    totp_keyring=None,
    totp_legacy_key=None,
    *,
    required=False,
):
    if raw_keyring is None:
        raw_keyring = getattr(settings, "ARCHIVE_ENCRYPTION_KEYS", "")
    if not raw_keyring:
        if required:
            raise ImproperlyConfigured(
                "ARCHIVE_ENCRYPTION_KEYS is required for encrypted Archive storage."
            )
        raise ArchiveKeyUnavailable("Archive encryption keys are not configured.")

    try:
        configured = json.loads(raw_keyring)
    except (TypeError, json.JSONDecodeError) as error:
        raise ImproperlyConfigured(
            "ARCHIVE_ENCRYPTION_KEYS must be a JSON object of versioned keys."
        ) from error
    if not isinstance(configured, dict) or not configured:
        raise ImproperlyConfigured(
            "ARCHIVE_ENCRYPTION_KEYS must contain at least one versioned key."
        )

    keys = {}
    for version, value in configured.items():
        if not isinstance(version, str) or not _KEY_VERSION_PATTERN.fullmatch(version):
            raise ImproperlyConfigured(
                "Archive key versions must be positive decimal integers up to 32767."
            )
        number = int(version)
        if number > 32767:
            raise ImproperlyConfigured(
                "Archive key versions must be positive decimal integers up to 32767."
            )
        key = _decode_key(value)
        if key in keys.values():
            raise ImproperlyConfigured(
                "Each Archive key version must use distinct key material."
            )
        keys[number] = key

    if django_secret_key is None:
        django_secret_key = getattr(settings, "SECRET_KEY", "")
    if totp_keyring is None:
        totp_keyring = getattr(settings, "TOTP_ENCRYPTION_KEYS", "")
    if totp_legacy_key is None:
        totp_legacy_key = getattr(settings, "TOTP_ENCRYPTION_KEY", "")
    other_material = _decode_optional_material(django_secret_key)
    other_material.update(_totp_key_material(totp_keyring, totp_legacy_key))
    if any(key in other_material for key in keys.values()):
        raise ImproperlyConfigured(
            "Archive keys must be independent from Django and TOTP key material."
        )

    if active_version is None:
        active_version = getattr(settings, "ARCHIVE_ACTIVE_KEY_VERSION", "1")
    if not isinstance(active_version, str) or not _KEY_VERSION_PATTERN.fullmatch(
        active_version
    ):
        raise ImproperlyConfigured(
            "ARCHIVE_ACTIVE_KEY_VERSION must identify a configured Archive key."
        )
    active_number = int(active_version)
    if active_number not in keys:
        raise ImproperlyConfigured(
            "ARCHIVE_ACTIVE_KEY_VERSION must identify a configured Archive key."
        )
    return keys, active_number


def validate_archive_keyring(
    keyring=None,
    active_version=None,
    django_secret_key=None,
    totp_keyring=None,
    totp_legacy_key=None,
    *,
    required=False,
):
    return _configured_keyring(
        raw_keyring=keyring,
        active_version=active_version,
        django_secret_key=django_secret_key,
        totp_keyring=totp_keyring,
        totp_legacy_key=totp_legacy_key,
        required=required,
    )


def active_key_version():
    return _configured_keyring()[1]


def _key_for_version(version):
    keys, _active = _configured_keyring()
    try:
        return keys[version]
    except KeyError as error:
        raise ArchiveKeyUnavailable(
            "The required Archive key version is unavailable."
        ) from error


def _dek_wrap_aad(document_id, version_id, key_version, wrap_version):
    if (
        not isinstance(key_version, int)
        or not 1 <= key_version <= 32767
        or wrap_version != DEK_WRAP_AES_256_GCM
    ):
        raise ArchiveIntegrityError("Archive key envelope metadata is invalid.")
    return (
        _DEK_WRAP_DOMAIN
        + wrap_version.to_bytes(1, "big")
        + key_version.to_bytes(2, "big")
        + _identity_bytes(document_id)
        + _identity_bytes(version_id)
    )


def wrap_data_key(data_key, key_version=None, *, document_id, version_id):
    if len(data_key) != 32:
        raise ArchiveIntegrityError("Archive data key must contain 32 bytes.")
    keys, active = _configured_keyring()
    version = key_version or active
    try:
        key = keys[version]
    except KeyError as error:
        raise ArchiveKeyUnavailable(
            "The active Archive key version is unavailable."
        ) from error
    nonce = os.urandom(DEK_WRAP_NONCE_SIZE)
    envelope = nonce + AESGCM(key).encrypt(
        nonce,
        bytes(data_key),
        _dek_wrap_aad(
            document_id,
            version_id,
            version,
            DEK_WRAP_AES_256_GCM,
        ),
    )
    return envelope, version, DEK_WRAP_AES_256_GCM


def new_data_key(*, document_id, version_id, key_version=None):
    data_key = os.urandom(32)
    wrapped_data_key, version, wrap_version = wrap_data_key(
        data_key,
        key_version,
        document_id=document_id,
        version_id=version_id,
    )
    return data_key, wrapped_data_key, version, wrap_version


def unwrap_data_key(
    wrapped_data_key,
    key_version,
    *,
    document_id,
    version_id,
    key_wrap_version,
):
    key = _key_for_version(key_version)
    try:
        envelope = bytes(wrapped_data_key)
        if key_wrap_version == LEGACY_DEK_WRAP_AES_KW:
            if len(envelope) != 40:
                raise ArchiveIntegrityError(
                    "Legacy Archive key envelope has an invalid length."
                )
            data_key = aes_key_unwrap(key, envelope)
        elif key_wrap_version == DEK_WRAP_AES_256_GCM:
            if len(envelope) != DEK_WRAP_ENVELOPE_SIZE:
                raise ArchiveIntegrityError(
                    "Archive key envelope has an invalid length."
                )
            nonce = envelope[:DEK_WRAP_NONCE_SIZE]
            data_key = AESGCM(key).decrypt(
                nonce,
                envelope[DEK_WRAP_NONCE_SIZE:],
                _dek_wrap_aad(
                    document_id,
                    version_id,
                    key_version,
                    key_wrap_version,
                ),
            )
        else:
            raise ArchiveIntegrityError(
                "Archive key envelope version is unsupported."
            )
        if len(data_key) != 32:
            raise ArchiveIntegrityError("Archive data key has an invalid length.")
        return data_key
    except ArchiveIntegrityError:
        raise
    except (InvalidTag, InvalidUnwrap, ValueError, TypeError) as error:
        raise ArchiveIntegrityError(
            "The Archive key envelope failed authentication."
        ) from error


def rewrap_data_key(
    wrapped_data_key,
    old_version,
    new_version=None,
    *,
    document_id,
    version_id,
    key_wrap_version,
):
    data_key = unwrap_data_key(
        wrapped_data_key,
        old_version,
        document_id=document_id,
        version_id=version_id,
        key_wrap_version=key_wrap_version,
    )
    new_wrapped, target_version, target_wrap_version = wrap_data_key(
        data_key,
        new_version,
        document_id=document_id,
        version_id=version_id,
    )
    if not hmac.compare_digest(
        unwrap_data_key(
            new_wrapped,
            target_version,
            document_id=document_id,
            version_id=version_id,
            key_wrap_version=target_wrap_version,
        ),
        data_key,
    ):
        raise ArchiveIntegrityError("The Archive key rewrap check failed.")
    return new_wrapped, target_version, data_key, target_wrap_version


def _nonce(prefix, counter):
    if len(prefix) != 8 or counter < 0 or counter > 0xFFFFFFFF:
        raise ArchiveIntegrityError("Invalid Archive nonce parameters.")
    return prefix + counter.to_bytes(4, "big")


def _identity_bytes(value):
    try:
        return (value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))).bytes
    except (ValueError, TypeError, AttributeError) as error:
        raise ArchiveIntegrityError("Invalid Archive object identity.") from error


def _metadata_aad_part(original_name, detected_mime):
    try:
        filename = original_name.encode("utf-8")
        mime = detected_mime.encode("ascii")
    except (AttributeError, UnicodeEncodeError) as error:
        raise ArchiveIntegrityError("Archive metadata encoding is invalid.") from error
    if len(filename) > 0xFFFF or len(mime) > 0xFFFF:
        raise ArchiveIntegrityError("Archive metadata is too large.")
    return (
        len(filename).to_bytes(2, "big")
        + filename
        + len(mime).to_bytes(2, "big")
        + mime
    )


def _manifest_aad(header, document_id, version_id, original_name, detected_mime):
    return (
        _MANIFEST_DOMAIN
        + _identity_bytes(document_id)
        + _identity_bytes(version_id)
        + header
        + _metadata_aad_part(original_name, detected_mime)
    )


def _chunk_aad(
    header,
    document_id,
    version_id,
    original_name,
    detected_mime,
    index,
    plaintext_size,
):
    return (
        _CHUNK_DOMAIN
        + _identity_bytes(document_id)
        + _identity_bytes(version_id)
        + header
        + _metadata_aad_part(original_name, detected_mime)
        + index.to_bytes(4, "big")
        + plaintext_size.to_bytes(4, "big")
    )


def _read_exact(stream, size):
    chunks = []
    remaining = size
    while remaining:
        chunk = stream.read(remaining)
        if not chunk:
            raise ArchiveIntegrityError("Archive content is truncated.")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _stream_size(stream):
    try:
        position = stream.tell()
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(position)
    except (AttributeError, OSError) as error:
        raise ArchiveIntegrityError("Archive stream must be seekable.") from error
    return size


def encrypt_stream(
    source,
    destination,
    *,
    document_id,
    version_id,
    plaintext_size,
    data_key=None,
    nonce_prefix=None,
    original_name="document.bin",
    detected_mime="application/octet-stream",
):
    if not isinstance(plaintext_size, int) or not 0 <= plaintext_size <= MAX_PLAINTEXT_BYTES:
        raise ValueError("Archive plaintext size is outside format v1 limits.")
    chunk_count = (plaintext_size + CHUNK_SIZE - 1) // CHUNK_SIZE
    nonce_prefix = nonce_prefix or os.urandom(8)
    if data_key is None:
        (
            data_key,
            wrapped_data_key,
            key_version,
            key_wrap_version,
        ) = new_data_key(
            document_id=document_id,
            version_id=version_id,
        )
    else:
        wrapped_data_key = None
        key_version = None
        key_wrap_version = None
    header = HEADER.pack(
        MAGIC,
        FORMAT_VERSION,
        0,
        CHUNK_SIZE,
        plaintext_size,
        chunk_count,
        nonce_prefix,
    )
    cipher = AESGCM(data_key)
    digest = hashlib.sha256()
    try:
        source.seek(0)
    except (AttributeError, OSError) as error:
        raise ValueError("Archive upload stream must be seekable.") from error

    destination.write(header)
    remaining = plaintext_size
    for index in range(1, chunk_count + 1):
        length = min(CHUNK_SIZE, remaining)
        plaintext = _read_exact(source, length)
        digest.update(plaintext)
        destination.write(
            cipher.encrypt(
                _nonce(nonce_prefix, index),
                plaintext,
                _chunk_aad(
                    header,
                    document_id,
                    version_id,
                    original_name,
                    detected_mime,
                    index,
                    length,
                ),
            )
        )
        remaining -= length
    if source.read(1):
        raise ValueError("Archive upload stream exceeds its declared size.")

    destination.write(
        cipher.encrypt(
            _nonce(nonce_prefix, 0),
            digest.digest(),
            _manifest_aad(
                header,
                document_id,
                version_id,
                original_name,
                detected_mime,
            ),
        )
    )
    return {
        "format_version": FORMAT_VERSION,
        "key_version": key_version,
        "key_wrap_version": key_wrap_version,
        "wrapped_dek": wrapped_data_key,
        "sha256": digest.hexdigest(),
        "file_size": plaintext_size,
        "ciphertext_size": (
            HEADER_SIZE + plaintext_size + (chunk_count * 16) + MANIFEST_SIZE
        ),
    }


def decrypt_stream(
    source,
    destination,
    *,
    document_id,
    version_id,
    wrapped_dek,
    key_version,
    key_wrap_version,
    expected_size=None,
    expected_sha256=None,
    original_name="document.bin",
    detected_mime="application/octet-stream",
):
    total_size = _stream_size(source)
    if total_size < HEADER_SIZE + MANIFEST_SIZE:
        raise ArchiveIntegrityError("Archive container is truncated.")
    source.seek(0)
    header = _read_exact(source, HEADER_SIZE)
    try:
        magic, version, flags, chunk_size, plaintext_size, chunk_count, nonce_prefix = (
            HEADER.unpack(header)
        )
    except struct.error as error:
        raise ArchiveIntegrityError("Archive header is invalid.") from error
    if (
        magic != MAGIC
        or version != FORMAT_VERSION
        or flags != 0
        or chunk_size != CHUNK_SIZE
        or plaintext_size > MAX_PLAINTEXT_BYTES
        or chunk_count != (plaintext_size + CHUNK_SIZE - 1) // CHUNK_SIZE
        or chunk_count > 0xFFFFFFFF
    ):
        raise ArchiveIntegrityError("Archive header is invalid.")
    expected_container_size = (
        HEADER_SIZE + plaintext_size + (chunk_count * 16) + MANIFEST_SIZE
    )
    if total_size != expected_container_size:
        raise ArchiveIntegrityError("Archive container length is invalid.")
    if expected_size is not None and plaintext_size != expected_size:
        raise ArchiveIntegrityError("Archive metadata does not match its header.")

    data_key = unwrap_data_key(
        wrapped_dek,
        key_version,
        document_id=document_id,
        version_id=version_id,
        key_wrap_version=key_wrap_version,
    )
    cipher = AESGCM(data_key)
    digest = hashlib.sha256()
    remaining = plaintext_size
    for index in range(1, chunk_count + 1):
        length = min(CHUNK_SIZE, remaining)
        encrypted = _read_exact(source, length + 16)
        try:
            plaintext = cipher.decrypt(
                _nonce(nonce_prefix, index),
                encrypted,
                _chunk_aad(
                    header,
                    document_id,
                    version_id,
                    original_name,
                    detected_mime,
                    index,
                    length,
                ),
            )
        except InvalidTag as error:
            raise ArchiveIntegrityError(
                "Archive chunk authentication failed."
            ) from error
        if len(plaintext) != length:
            raise ArchiveIntegrityError("Archive chunk length is invalid.")
        destination.write(plaintext)
        digest.update(plaintext)
        remaining -= length

    encrypted_manifest = _read_exact(source, MANIFEST_SIZE)
    try:
        manifest_hash = cipher.decrypt(
            _nonce(nonce_prefix, 0),
            encrypted_manifest,
            _manifest_aad(
                header,
                document_id,
                version_id,
                original_name,
                detected_mime,
            ),
        )
    except InvalidTag as error:
        raise ArchiveIntegrityError(
            "Archive manifest authentication failed."
        ) from error
    actual_hash = digest.digest()
    if (
        len(manifest_hash) != 32
        or not hmac_compare(manifest_hash, actual_hash)
        or (expected_sha256 is not None and actual_hash.hex() != expected_sha256)
    ):
        raise ArchiveIntegrityError("Archive plaintext digest does not match.")
    if source.read(1):
        raise ArchiveIntegrityError("Archive container has trailing data.")
    return {
        "file_size": plaintext_size,
        "sha256": actual_hash.hex(),
        "format_version": version,
    }


def hmac_compare(left, right):
    return hmac.compare_digest(left, right)
