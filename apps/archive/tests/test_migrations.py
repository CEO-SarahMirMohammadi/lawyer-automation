import uuid
from datetime import date
from importlib import import_module
from types import SimpleNamespace

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from apps.accounts.models import User
from apps.cases.models import Case, CaseListValue
from apps.clients.models import ClientProfile


class ArchiveKeyWrapMigrationTests(TransactionTestCase):
    migrate_from = ("archive", "0003_archive_encrypted_versions")

    def setUp(self):
        super().setUp()
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_from])
        old_apps = executor.loader.project_state([self.migrate_from]).apps
        OldDocument = old_apps.get_model("archive", "Document")
        OldDocumentVersion = old_apps.get_model("archive", "DocumentVersion")

        user = User.objects.create_user(mobile="09125551001")
        profile = ClientProfile.objects.create(user=user, full_name="Migration client")
        case_type = CaseListValue.objects.create(
            kind=CaseListValue.Kind.TYPE,
            label="Migration type",
        )
        stage = CaseListValue.objects.create(
            kind=CaseListValue.Kind.STAGE,
            label="Migration stage",
        )
        case = Case.objects.create(
            client_profile=profile,
            title="Migration case",
            opened_on=date(2025, 1, 1),
            case_type=case_type,
            stage=stage,
        )
        document = OldDocument.objects.create(
            case_id=case.pk,
            original_name="legacy.pdf",
        )
        OldDocumentVersion.objects.create(
            document_id=document.pk,
            version_number=1,
            original_name="legacy.pdf",
            storage_id=uuid.uuid4(),
            file_size=1,
            detected_mime="application/pdf",
            sha256="a" * 64,
            format_version=1,
            key_version=1,
            wrapped_dek=b"x" * 40,
            storage_state="ready",
            uploaded_by_id=uuid.uuid4(),
        )

        latest_executor = MigrationExecutor(connection)
        latest_executor.migrate(latest_executor.loader.graph.leaf_nodes())
        self.apps = MigrationExecutor(connection).loader.project_state().apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_existing_kw_envelopes_are_marked_legacy_and_gcm_reverse_is_blocked(self):
        DocumentVersion = self.apps.get_model("archive", "DocumentVersion")
        version = DocumentVersion.objects.get(original_name="legacy.pdf")
        self.assertEqual(version.key_wrap_version, 1)

        version.key_wrap_version = 2
        version.save(update_fields=("key_wrap_version",))
        migration = import_module(
            "apps.archive.migrations.0004_archive_gcm_dek_envelopes"
        )
        with self.assertRaisesRegex(RuntimeError, "AES-256-GCM Archive key envelopes"):
            migration._prevent_reverse_after_gcm_envelopes(
                self.apps,
                SimpleNamespace(connection=connection),
            )
