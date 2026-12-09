import os
from pathlib import Path

from .base import *  # noqa: F403
from apps.accounts.security import validate_keyring
from apps.archive.crypto import validate_archive_keyring

Path(DATABASES["default"]["NAME"]).parent.mkdir(  # noqa: F405
    parents=True,
    exist_ok=True,
)

DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get(
        "DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]"
    ).split(",")
    if host.strip()
]

if TOTP_ENCRYPTION_KEYS or TOTP_ENCRYPTION_KEY:  # noqa: F405
    validate_keyring(
        keyring=TOTP_ENCRYPTION_KEYS,  # noqa: F405
        legacy_key=TOTP_ENCRYPTION_KEY,  # noqa: F405
        active_version=TOTP_ACTIVE_KEY_VERSION,  # noqa: F405
        django_secret_key=SECRET_KEY,  # noqa: F405
    )

if ARCHIVE_ENCRYPTION_KEYS:  # noqa: F405
    validate_archive_keyring(
        keyring=ARCHIVE_ENCRYPTION_KEYS,  # noqa: F405
        active_version=ARCHIVE_ACTIVE_KEY_VERSION,  # noqa: F405
        django_secret_key=SECRET_KEY,  # noqa: F405
        totp_keyring=TOTP_ENCRYPTION_KEYS,  # noqa: F405
        totp_legacy_key=TOTP_ENCRYPTION_KEY,  # noqa: F405
    )
