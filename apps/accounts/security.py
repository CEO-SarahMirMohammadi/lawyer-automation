import base64
import binascii
import hmac
import json
import os
import re

import pyotp
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone


_KEY_VERSION_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,32}\Z")


def _configured_keyring(
    raw_keyring=None,
    legacy_key=None,
    configured_active_version=None,
    django_secret_key=None,
):
    if raw_keyring is None:
        raw_keyring = getattr(settings, "TOTP_ENCRYPTION_KEYS", "")
    if raw_keyring:
        try:
            configured_keys = json.loads(raw_keyring)
        except (TypeError, json.JSONDecodeError) as error:
            raise ImproperlyConfigured(
                "TOTP_ENCRYPTION_KEYS must be a JSON object of versioned keys."
            ) from error
        if not isinstance(configured_keys, dict) or not configured_keys:
            raise ImproperlyConfigured(
                "TOTP_ENCRYPTION_KEYS must contain at least one versioned key."
            )
    else:
        if legacy_key is None:
            legacy_key = getattr(settings, "TOTP_ENCRYPTION_KEY", "")
        if not legacy_key:
            raise ImproperlyConfigured(
                "TOTP_ENCRYPTION_KEYS or TOTP_ENCRYPTION_KEY is required for lawyer 2FA."
            )
        configured_keys = {"1": legacy_key}

    keys = {}
    for version, value in configured_keys.items():
        if (
            not isinstance(version, str)
            or not _KEY_VERSION_PATTERN.fullmatch(version)
            or not isinstance(value, str)
            or not value
        ):
            raise ImproperlyConfigured(
                "Each TOTP key must have a valid version and Base64 value."
            )
        try:
            key = base64.b64decode(
                value.encode("ascii"),
                altchars=b"-_",
                validate=True,
            )
        except (UnicodeEncodeError, binascii.Error, ValueError) as error:
            raise ImproperlyConfigured(
                "TOTP keys must be URL-safe Base64 encodings of 32 random bytes."
            ) from error
        if len(key) != 32:
            raise ImproperlyConfigured(
                "Each TOTP key must decode to exactly 32 bytes."
            )
        if key in keys.values():
            raise ImproperlyConfigured(
                "Each configured TOTP key version must use distinct key material."
            )
        keys[version] = key

    if django_secret_key is None:
        django_secret_key = getattr(settings, "SECRET_KEY", "")
    secret_material = {django_secret_key.encode("utf-8")}
    try:
        decoded_secret = base64.b64decode(
            django_secret_key.encode("ascii"),
            altchars=b"-_",
            validate=True,
        )
    except (UnicodeEncodeError, binascii.Error, ValueError):
        decoded_secret = None
    if decoded_secret is not None and len(decoded_secret) == 32:
        secret_material.add(decoded_secret)
    if any(key in secret_material for key in keys.values()):
        raise ImproperlyConfigured(
            "TOTP encryption keys must be independent from DJANGO_SECRET_KEY."
        )

    active_version = configured_active_version
    if active_version is None:
        active_version = getattr(settings, "TOTP_ACTIVE_KEY_VERSION", "1")
    if not isinstance(active_version, str) or active_version not in keys:
        raise ImproperlyConfigured(
            "TOTP_ACTIVE_KEY_VERSION must identify a configured TOTP key."
        )
    return keys, active_version


def validate_keyring(
    keyring=None,
    legacy_key=None,
    active_version=None,
    django_secret_key=None,
):
    if (
        keyring is None
        and legacy_key is None
        and active_version is None
        and django_secret_key is None
    ):
        _configured_keyring()
    else:
        _configured_keyring(
            keyring,
            legacy_key,
            active_version,
            django_secret_key,
        )


def active_key_version():
    return _configured_keyring()[1]


def encryption_key(key_version=None):
    keys, active_version = _configured_keyring()
    version = key_version or active_version
    try:
        return keys[version]
    except KeyError as error:
        raise ImproperlyConfigured(
            f"TOTP encryption key version {version!r} is not configured."
        ) from error


def encrypt_totp_secret(secret, user_id, key_version=None):
    keys, active_version = _configured_keyring()
    version = key_version or active_version
    if version not in keys:
        raise ImproperlyConfigured(
            f"TOTP encryption key version {version!r} is not configured."
        )
    nonce = os.urandom(12)
    associated_data = str(user_id).encode("ascii")
    encrypted = AESGCM(keys[version]).encrypt(
        nonce,
        secret.encode("ascii"),
        associated_data,
    )
    value = base64.urlsafe_b64encode(nonce + encrypted).decode("ascii")
    return value, version


def decrypt_totp_secret(encrypted_secret, user_id, key_version=None):
    try:
        payload = base64.b64decode(
            encrypted_secret.encode("ascii"),
            altchars=b"-_",
            validate=True,
        )
        if len(payload) < 12 + 16:
            raise ValueError("Invalid encrypted TOTP payload.")
        nonce, ciphertext = payload[:12], payload[12:]
        secret = AESGCM(encryption_key(key_version)).decrypt(
            nonce,
            ciphertext,
            str(user_id).encode("ascii"),
        )
        return secret.decode("ascii")
    except (
        UnicodeDecodeError,
        UnicodeEncodeError,
        binascii.Error,
        InvalidTag,
        ValueError,
    ) as error:
        raise ImproperlyConfigured(
            "TOTP secret cannot be decrypted; verify the encryption key and stored data."
        ) from error


def new_totp_secret():
    return pyotp.random_base32()


def totp_uri(secret, mobile):
    return pyotp.TOTP(secret).provisioning_uri(
        name=mobile,
        issuer_name="Lawyer Office",
    )


def matching_totp_counter(secret, token, *, now=None, valid_window=1):
    if not isinstance(token, str) or not re.fullmatch(r"[0-9]{6}", token):
        return None

    totp = pyotp.TOTP(secret)
    current_counter = totp.timecode(now or timezone.now())
    for offset in (0, -1, 1):
        if abs(offset) > valid_window:
            continue
        counter = current_counter + offset
        if counter >= 0 and hmac.compare_digest(totp.generate_otp(counter), token):
            return counter
    return None


def verify_totp(secret, token, *, now=None, valid_window=1):
    return (
        matching_totp_counter(
            secret,
            token,
            now=now,
            valid_window=valid_window,
        )
        is not None
    )
