from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.urls import resolve, reverse

from apps.accounts.views import client_login, lawyer_login


class HomepageTests(SimpleTestCase):
    def test_homepage_uses_public_template(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "public/index.html")
        self.assertNotContains(response, "{%")

    def test_homepage_login_links_use_named_routes(self):
        response = self.client.get("/")

        expected_views = {
            "client_login": client_login,
            "lawyer_login": lawyer_login,
        }

        for route_name, expected_view in expected_views.items():
            with self.subTest(route_name=route_name):
                url = reverse(route_name)
                match = resolve(url)
                self.assertEqual(match.view_name, route_name)
                self.assertIs(match.func, expected_view)

        client_url = reverse("client_login")
        lawyer_url = reverse("lawyer_login")
        self.assertContains(response, f'href="{client_url}"', count=2)
        self.assertContains(response, f'href="{lawyer_url}"', count=1)

    def test_login_pages_resolve_and_return_http_200(self):
        for route_name in ("client_login", "lawyer_login"):
            with self.subTest(route_name=route_name):
                response = self.client.get(reverse(route_name))
                self.assertEqual(response.status_code, 200)


class FoundationTests(TestCase):
    def test_health_endpoint_returns_minimal_status(self):
        response = self.client.get("/healthz")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok")

    def test_sqlite_connection_uses_required_pragmas(self):
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA journal_mode")
            journal_mode = cursor.fetchone()[0]
            cursor.execute("PRAGMA foreign_keys")
            foreign_keys = cursor.fetchone()[0]
            cursor.execute("PRAGMA busy_timeout")
            busy_timeout = cursor.fetchone()[0]

        self.assertEqual(journal_mode.lower(), "wal")
        self.assertEqual(foreign_keys, 1)
        self.assertEqual(busy_timeout, 20000)

    def test_sqlite_fts5_extension_is_available(self):
        table_name = "foundation_fts5_probe"
        with connection.cursor() as cursor:
            cursor.execute(
                f"CREATE VIRTUAL TABLE temp.{table_name} USING fts5(content)"
            )
            try:
                cursor.execute(
                    f"INSERT INTO temp.{table_name}(content) VALUES (%s)",
                    ["lawyer archive token"],
                )
                cursor.execute(
                    f"SELECT count(*) FROM temp.{table_name} "
                    f"WHERE {table_name} MATCH %s",
                    ["archive"],
                )
                self.assertEqual(cursor.fetchone()[0], 1)
            finally:
                cursor.execute(f"DROP TABLE temp.{table_name}")
