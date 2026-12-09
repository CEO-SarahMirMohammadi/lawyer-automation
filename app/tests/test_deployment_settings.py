from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.settings.database import postgres_database_from_url


class PostgreSQLDatabaseSettingsTests(SimpleTestCase):
    def test_database_url_configures_postgresql_and_tls(self):
        database = postgres_database_from_url(
            "postgresql://test%40user:test%2Fpassword@db.example/testdb"
            "?sslmode=verify-full&channel_binding=require"
        )

        self.assertEqual(database["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(database["NAME"], "testdb")
        self.assertEqual(database["USER"], "test@user")
        self.assertEqual(database["PASSWORD"], "test/password")
        self.assertEqual(database["OPTIONS"]["sslmode"], "verify-full")
        self.assertEqual(database["OPTIONS"]["channel_binding"], "require")
        self.assertEqual(database["OPTIONS"]["connect_timeout"], 10)
        self.assertTrue(database["CONN_HEALTH_CHECKS"])
        self.assertTrue(database["DISABLE_SERVER_SIDE_CURSORS"])

    def test_database_url_defaults_to_tls(self):
        database = postgres_database_from_url(
            "postgresql://test-user:test-password@db.example/testdb"
        )

        self.assertEqual(database["OPTIONS"]["sslmode"], "require")

    def test_missing_database_url_fails_without_fallback(self):
        with self.assertRaisesMessage(
            ImproperlyConfigured,
            "DATABASE_URL is required in production.",
        ):
            postgres_database_from_url("")

    def test_non_postgresql_database_url_is_rejected(self):
        with self.assertRaisesMessage(
            ImproperlyConfigured,
            "DATABASE_URL must identify a PostgreSQL database, user, and host.",
        ):
            postgres_database_from_url(
                "sqlite:///tmp/staging.sqlite3"
            )

    def test_database_url_cannot_disable_tls(self):
        with self.assertRaisesMessage(
            ImproperlyConfigured,
            "DATABASE_URL must require TLS using PostgreSQL sslmode.",
        ):
            postgres_database_from_url(
                "postgresql://test-user:test-password@db.example/testdb"
                "?sslmode=disable"
            )

    def test_invalid_database_url_error_does_not_expose_url(self):
        secret_url = "postgresql://user:do-not-print@[invalid-host/testdb"

        with self.assertRaises(ImproperlyConfigured) as raised:
            postgres_database_from_url(secret_url)

        self.assertNotIn(secret_url, str(raised.exception))
