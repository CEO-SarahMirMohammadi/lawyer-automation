from urllib.parse import urlsplit

import dj_database_url
from django.core.exceptions import ImproperlyConfigured


def postgres_database_from_url(database_url):
    if not database_url:
        raise ImproperlyConfigured("DATABASE_URL is required in production.")

    try:
        parsed_url = urlsplit(database_url)
    except ValueError:
        raise ImproperlyConfigured(
            "DATABASE_URL must be a valid PostgreSQL connection URL."
        ) from None

    if (
        parsed_url.scheme.lower() not in {"postgres", "postgresql"}
        or not parsed_url.hostname
        or not parsed_url.path.strip("/")
        or parsed_url.username is None
    ):
        raise ImproperlyConfigured(
            "DATABASE_URL must identify a PostgreSQL database, user, and host."
        )

    try:
        database = dj_database_url.parse(
            database_url,
            conn_max_age=300,
            conn_health_checks=True,
            disable_server_side_cursors=True,
        )
    except (TypeError, ValueError):
        raise ImproperlyConfigured(
            "DATABASE_URL must be a valid PostgreSQL connection URL."
        ) from None

    if database["ENGINE"] != "django.db.backends.postgresql":
        raise ImproperlyConfigured(
            "DATABASE_URL must use the PostgreSQL Django backend."
        )

    options = database.setdefault("OPTIONS", {})
    sslmode = options.get("sslmode", "require").lower()
    if sslmode not in {"require", "verify-ca", "verify-full"}:
        raise ImproperlyConfigured(
            "DATABASE_URL must require TLS using PostgreSQL sslmode."
        )
    options["sslmode"] = sslmode
    options.setdefault("connect_timeout", 10)
    return database
