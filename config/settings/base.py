import ipaddress
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parents[2]

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set in the environment.")

DEBUG = False
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "app.apps.WebsiteConfig",
    "apps.accounts.apps.AccountsConfig",
    "apps.clients.apps.ClientsConfig",
    "apps.cases.apps.CasesConfig",
    "apps.archive.apps.ArchiveConfig",
    "apps.deadlines.apps.DeadlinesConfig",
]

MIDDLEWARE = [
    "apps.accounts.middleware.TrustedProxyHeadersMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.AdminLoginAttemptMiddleware",
    "apps.accounts.middleware.LawyerMfaMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

FILE_UPLOAD_HANDLERS = [
    "apps.archive.uploads.PrivateArchiveUploadHandler",
    "django.core.files.uploadhandler.MemoryFileUploadHandler",
    "django.core.files.uploadhandler.TemporaryFileUploadHandler",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "app" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "/Account/Login"
TOTP_ENCRYPTION_KEY = os.environ.get("TOTP_ENCRYPTION_KEY", "")
TOTP_ENCRYPTION_KEYS = os.environ.get("TOTP_ENCRYPTION_KEYS", "")
TOTP_ACTIVE_KEY_VERSION = os.environ.get("TOTP_ACTIVE_KEY_VERSION", "1")
ARCHIVE_ENCRYPTION_KEYS = os.environ.get("ARCHIVE_ENCRYPTION_KEYS", "")
ARCHIVE_ACTIVE_KEY_VERSION = os.environ.get("ARCHIVE_ACTIVE_KEY_VERSION", "1")
OTP_DELIVERY_BACKEND = os.environ.get("OTP_DELIVERY_BACKEND", "")
SESSION_COOKIE_AGE = 60 * 60
SESSION_EXPIRE_AT_BROWSER_CLOSE = True

trusted_proxy_values = [
    value.strip()
    for value in os.environ.get("OTP_TRUSTED_PROXY_IPS", "").split(",")
    if value.strip()
]
try:
    TRUSTED_PROXY_NETWORKS = tuple(
        ipaddress.ip_network(value, strict=False)
        for value in trusted_proxy_values
    )
except ValueError as error:
    raise ImproperlyConfigured(
        "OTP_TRUSTED_PROXY_IPS must contain valid IP addresses or CIDR networks."
    ) from error

trust_proxy_headers_value = os.environ.get(
    "DJANGO_TRUST_PROXY_HEADERS",
    "0",
).strip().lower()
if trust_proxy_headers_value not in {"0", "1", "false", "true"}:
    raise ImproperlyConfigured(
        "DJANGO_TRUST_PROXY_HEADERS must be 0/1 or false/true."
    )
DJANGO_TRUST_PROXY_HEADERS = trust_proxy_headers_value in {"1", "true"}

database_path = Path(
    os.environ.get(
        "DATABASE_PATH",
        str(BASE_DIR / "var" / "db" / "lawyersite.sqlite3"),
    )
)
if not database_path.is_absolute():
    database_path = BASE_DIR / database_path
database_path.parent.mkdir(parents=True, exist_ok=True)

SQLITE_BUSY_TIMEOUT_MS = int(os.environ.get("SQLITE_BUSY_TIMEOUT_MS", "20000"))
if SQLITE_BUSY_TIMEOUT_MS <= 0:
    raise ImproperlyConfigured("SQLITE_BUSY_TIMEOUT_MS must be a positive integer.")

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": database_path,
        "OPTIONS": {"timeout": SQLITE_BUSY_TIMEOUT_MS / 1000},
        "TEST": {
            "NAME": str(database_path.with_name(f"test_{database_path.name}"))
        },
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "fa"
TIME_ZONE = os.environ.get("SITE_TIME_ZONE", "Asia/Tehran")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "var" / "static"

archive_storage_value = os.environ.get("ARCHIVE_STORAGE_ROOT", "").strip()
ARCHIVE_STORAGE_ROOT = (
    Path(archive_storage_value).expanduser().resolve()
    if archive_storage_value
    else None
)
def _positive_setting(name, default):
    try:
        value = int(os.environ.get(name, str(default)))
    except ValueError as error:
        raise ImproperlyConfigured(f"{name} must be a positive integer.") from error
    if value <= 0:
        raise ImproperlyConfigured(f"{name} must be a positive integer.")
    return value


ARCHIVE_MAX_UPLOAD_BYTES = _positive_setting(
    "ARCHIVE_MAX_UPLOAD_BYTES",
    100 * 1024 * 1024,
)
if ARCHIVE_MAX_UPLOAD_BYTES > 100 * 1024 * 1024:
    raise ImproperlyConfigured(
        "ARCHIVE_MAX_UPLOAD_BYTES cannot exceed the Archive format v1 limit."
    )
ARCHIVE_STAGING_QUOTA_BYTES = _positive_setting(
    "ARCHIVE_STAGING_QUOTA_BYTES",
    512 * 1024 * 1024,
)
ARCHIVE_MAX_DOCX_ENTRIES = _positive_setting(
    "ARCHIVE_MAX_DOCX_ENTRIES",
    2_000,
)
ARCHIVE_MAX_DOCX_CENTRAL_DIRECTORY_BYTES = _positive_setting(
    "ARCHIVE_MAX_DOCX_CENTRAL_DIRECTORY_BYTES",
    10 * 1024 * 1024,
)

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
