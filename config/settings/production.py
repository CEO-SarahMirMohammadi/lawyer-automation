import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .database import postgres_database_from_url
from apps.accounts.security import validate_keyring
from apps.archive.crypto import validate_archive_keyring

DEBUG = False
if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:  # noqa: F405
    raise ImproperlyConfigured(
        "DJANGO_ALLOWED_HOSTS must list explicit production hostnames."
    )
validate_keyring(
    keyring=TOTP_ENCRYPTION_KEYS,  # noqa: F405
    legacy_key=TOTP_ENCRYPTION_KEY,  # noqa: F405
    active_version=TOTP_ACTIVE_KEY_VERSION,  # noqa: F405
    django_secret_key=SECRET_KEY,  # noqa: F405
)
validate_archive_keyring(
    keyring=ARCHIVE_ENCRYPTION_KEYS,  # noqa: F405
    active_version=ARCHIVE_ACTIVE_KEY_VERSION,  # noqa: F405
    django_secret_key=SECRET_KEY,  # noqa: F405
    totp_keyring=TOTP_ENCRYPTION_KEYS,  # noqa: F405
    totp_legacy_key=TOTP_ENCRYPTION_KEY,  # noqa: F405
    required=True,
)
DATABASES = {
    "default": postgres_database_from_url(os.environ.get("DATABASE_URL", "")),
}

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]
if any(not origin.lower().startswith("https://") for origin in CSRF_TRUSTED_ORIGINS):
    raise ImproperlyConfigured(
        "Production CSRF_TRUSTED_ORIGINS entries must use HTTPS."
    )

if ARCHIVE_STORAGE_ROOT is None:  # noqa: F405
    raise ImproperlyConfigured(
        "ARCHIVE_STORAGE_ROOT must point to a private path outside the application tree."
    )
try:
    ARCHIVE_STORAGE_ROOT.relative_to(BASE_DIR)  # noqa: F405
except ValueError:
    pass
else:
    raise ImproperlyConfigured(
        "ARCHIVE_STORAGE_ROOT must be outside the application tree."
    )

MIDDLEWARE = [  # noqa: F405
    *MIDDLEWARE[:2],  # noqa: F405
    "whitenoise.middleware.WhiteNoiseMiddleware",
    *MIDDLEWARE[2:],  # noqa: F405
]
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

try:
    SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "31536000"))
except ValueError as error:
    raise ImproperlyConfigured(
        "SECURE_HSTS_SECONDS must be an integer greater than zero."
    ) from error
if SECURE_HSTS_SECONDS < 31_536_000:
    raise ImproperlyConfigured(
        "SECURE_HSTS_SECONDS must be at least one year in production."
    )
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False

if DJANGO_TRUST_PROXY_HEADERS:  # noqa: F405
    if not TRUSTED_PROXY_NETWORKS:  # noqa: F405
        raise ImproperlyConfigured(
            "Set OTP_TRUSTED_PROXY_IPS before trusting forwarded proxy headers."
        )
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
