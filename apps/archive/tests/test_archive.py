import base64
import hashlib
import io
import json
import struct
import tempfile
import uuid
import zipfile
from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.files.uploadhandler import StopUpload
from django.core.management import call_command
from django.core.management.base import CommandError
from django.apps import apps as django_apps
from django.db import close_old_connections
from django.core.management import call_command
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from PIL import Image
from pypdf import PdfWriter
from cryptography.hazmat.primitives.keywrap import aes_key_wrap

from apps.accounts.models import User
from apps.accounts.selectors import (
    get_authenticated_client_identity,
    get_authenticated_lawyer_identity,
)
from apps.archive.models import AccessAudit, Document, DocumentVersion, TrashEntry
from apps.archive.crypto import (
    ArchiveIntegrityError,
    LEGACY_DEK_WRAP_AES_KW,
    unwrap_data_key,
)
from apps.archive.services import (
    ArchiveEncryptionUnavailable,
    _add_document_version,
    download_document,
    TrashRecoveryExpired,
    _store_validated_upload,
    change_document_visibility,
    download_client_document,
    get_document_for_client,
    list_case_documents_for_client,
    record_client_document_view,
    restore_document,
    restore_document_version,
    trash_document,
    upload_document,
)
from apps.archive.storage import ArchiveStorageUnavailable
from apps.archive.uploads import (
    PrivateArchiveUploadHandler,
    cleanup_incomplete_uploads,
)
from apps.archive.validation import InvalidDocument, validate_upload
from apps.cases.models import CaseListValue
from apps.cases.services import create_case
from apps.clients.models import ClientProfile
from apps.clients.services import resolve_case_client_profile


_ARCHIVE_KEY_1 = base64.b64encode(b"\x51" * 32).decode("ascii")
_ARCHIVE_KEY_2 = base64.b64encode(b"\x62" * 32).decode("ascii")
_ARCHIVE_KEYRING = json.dumps({"1": _ARCHIVE_KEY_1, "2": _ARCHIVE_KEY_2})


class _CountingUploadSink:
    def __init__(self):
        self.bytes_written = 0
        self.closed = False

    def write(self, data):
        self.bytes_written += len(data)
        return len(data)

    def flush(self):
        return None

    def seek(self, offset):
        if offset != 0:
            raise OSError("Only rewind is supported.")
        return 0

    def close(self):
        self.closed = True


def _docx_bytes(content="sample"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr(
            "word/document.xml",
            f"<document>{content}</document>",
        )
    return buffer.getvalue()


def _pdf_bytes(encrypted=False, pages=1):
    buffer = io.BytesIO()
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=72, height=72)
    if encrypted:
        writer.encrypt("protected")
    writer.write(buffer)
    return buffer.getvalue()


class ArchiveValidationTests(TestCase):
    def test_docx_checks_metadata_without_extracting_or_decompressing(self):
        uploaded = SimpleUploadedFile("case.docx", _docx_bytes())
        with patch(
            "zipfile.ZipFile.open",
            side_effect=AssertionError("DOCX payload must not be decompressed"),
        ):
            result = validate_upload(uploaded)

        self.assertEqual(
            result["detected_mime"],
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        self.assertEqual(result["file_size"], len(_docx_bytes()))

    def test_docx_rejects_encrypted_zip_entries_and_invalid_extensions(self):
        encrypted = bytearray(_docx_bytes())
        local_header = encrypted.index(b"PK\x03\x04")
        flags = struct.unpack_from("<H", encrypted, local_header + 6)[0]
        struct.pack_into("<H", encrypted, local_header + 6, flags | 0x1)
        central_header = encrypted.index(b"PK\x01\x02")
        flags = struct.unpack_from("<H", encrypted, central_header + 8)[0]
        struct.pack_into("<H", encrypted, central_header + 8, flags | 0x1)

        with self.assertRaises(InvalidDocument):
            validate_upload(SimpleUploadedFile("case.docx", bytes(encrypted)))
        for filename in ("case.docm", "case.zip"):
            with self.subTest(filename=filename), self.assertRaises(InvalidDocument):
                validate_upload(SimpleUploadedFile(filename, _docx_bytes()))

    def test_docx_rejects_unsafe_paths_and_excessive_central_directory_entries(self):
        traversal = io.BytesIO()
        with zipfile.ZipFile(traversal, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("word/document.xml", "<document/>")
            archive.writestr("../outside.xml", "not read")
        traversal.name = "case.docx"
        with self.assertRaises(InvalidDocument):
            validate_upload(traversal)

        with override_settings(ARCHIVE_MAX_DOCX_ENTRIES=1):
            with self.assertRaises(InvalidDocument):
                validate_upload(SimpleUploadedFile("case.docx", _docx_bytes()))

    def test_pdf_rejects_encryption_and_trailing_non_whitespace(self):
        with self.assertRaisesRegex(
            InvalidDocument,
            "PDFهای رمزگذاری‌شده یا دارای رمز عبور پذیرفته نمی‌شوند.",
        ):
            validate_upload(SimpleUploadedFile("case.pdf", _pdf_bytes(encrypted=True)))

        trailing_data = SimpleUploadedFile("case.pdf", _pdf_bytes() + b"\nextra")
        with self.assertRaises(InvalidDocument):
            validate_upload(trailing_data)

    def test_pdf_rejects_incomplete_or_invalid_basic_structure(self):
        malformed = SimpleUploadedFile(
            "malformed.pdf",
            b"%PDF-1.7\nnot a valid PDF structure\n%%EOF",
        )
        truncated = SimpleUploadedFile("truncated.pdf", _pdf_bytes()[:-12])
        for uploaded in (malformed, truncated):
            with self.subTest(filename=uploaded.name), self.assertRaises(InvalidDocument):
                validate_upload(uploaded)

    def test_pdf_with_valid_basic_markers_is_accepted(self):
        result = validate_upload(SimpleUploadedFile("case.pdf", _pdf_bytes()))
        self.assertEqual(result["detected_mime"], "application/pdf")

    def test_jpeg_and_png_signatures_are_checked_without_decoding(self):
        jpeg_buffer = io.BytesIO()
        Image.new("RGB", (4, 4), "black").save(jpeg_buffer, format="JPEG")
        png_buffer = io.BytesIO()
        Image.new("RGB", (4, 4), "black").save(png_buffer, format="PNG")

        self.assertEqual(
            validate_upload(SimpleUploadedFile("scan.jpg", jpeg_buffer.getvalue()))[
                "detected_mime"
            ],
            "image/jpeg",
        )
        self.assertEqual(
            validate_upload(SimpleUploadedFile("scan.png", png_buffer.getvalue()))[
                "detected_mime"
            ],
            "image/png",
        )
        with patch(
            "PIL.Image.open",
            side_effect=AssertionError("images must not be decoded"),
        ):
            validate_upload(SimpleUploadedFile("scan.png", png_buffer.getvalue()))

    def test_browser_mime_is_ignored_and_non_allowlisted_extensions_are_rejected(self):
        png_buffer = io.BytesIO()
        Image.new("RGB", (4, 4), "black").save(png_buffer, format="PNG")
        result = validate_upload(
            SimpleUploadedFile(
                "scan.png",
                png_buffer.getvalue(),
                content_type="image/gif",
            )
        )
        self.assertEqual(result["detected_mime"], "image/png")
        with self.assertRaises(InvalidDocument):
            validate_upload(
                SimpleUploadedFile(
                    "scan.pdf",
                    png_buffer.getvalue(),
                    content_type="application/pdf",
                )
            )
        for filename in (
            "image.gif",
            "document.docm",
            "archive.zip",
            "image.svg",
            "page.html",
            "script.js",
            "program.exe",
        ):
            with self.subTest(filename=filename), self.assertRaises(InvalidDocument):
                validate_upload(SimpleUploadedFile(filename, b"not allowed"))

    def test_magic_mismatch_empty_and_oversized_files_are_rejected(self):
        for filename in ("bad.pdf", "bad.jpg", "bad.jpeg", "bad.png", "bad.docx"):
            with self.subTest(filename=filename), self.assertRaises(InvalidDocument):
                validate_upload(SimpleUploadedFile(filename, b"not a matching file"))

        with self.assertRaisesRegex(InvalidDocument, "خالی"):
            validate_upload(SimpleUploadedFile("empty.pdf", b""))

        with override_settings(ARCHIVE_MAX_UPLOAD_BYTES=10):
            with self.assertRaises(InvalidDocument):
                validate_upload(SimpleUploadedFile("large.pdf", b"x" * 11))


class ArchiveServiceTests(TestCase):
    def setUp(self):
        self.lawyer = User.objects.create_superuser(
            mobile="09127777771",
            password="Secure-test-Password-837!",
        )
        self.client_a = User.objects.create_user(mobile="09127777772")
        self.client_b = User.objects.create_user(mobile="09127777773")
        self.profile_a = ClientProfile.objects.create(
            user=self.client_a,
            full_name="موکل یک",
        )
        self.profile_b = ClientProfile.objects.create(
            user=self.client_b,
            full_name="موکل دو",
        )
        self.lawyer_identity = get_authenticated_lawyer_identity(self.lawyer)
        self.client_identity_a = get_authenticated_client_identity(self.client_a)
        self.client_identity_b = get_authenticated_client_identity(self.client_b)
        self.case_type = CaseListValue.objects.create(
            kind=CaseListValue.Kind.TYPE,
            label="حقوقی",
        )
        self.stage = CaseListValue.objects.create(
            kind=CaseListValue.Kind.STAGE,
            label="بدوی",
        )
        self.case_a = self._create_case(self.profile_a)
        self.case_b = self._create_case(self.profile_b)

    def _create_case(self, profile):
        reference = resolve_case_client_profile(
            profile.pk,
            identity=self.lawyer_identity,
        )
        return create_case(
            identity=self.lawyer_identity,
            client_profile_reference=reference,
            title=f"پروندهٔ {profile.full_name}",
            case_type_id=self.case_type.pk,
            stage_id=self.stage.pk,
            opened_on=date(2025, 3, 21),
        )

    def _document(self, case, visibility=Document.Visibility.LAWYER_PRIVATE):
        document = Document.objects.create(
            case=case,
            original_name="document.pdf",
            visibility=visibility,
        )
        DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_name="document.pdf",
            file_size=123,
            detected_mime="application/pdf",
            sha256="a" * 64,
            uploaded_by_id=self.lawyer.pk,
        )
        return document

    def test_client_can_read_only_explicitly_visible_documents_in_own_case(self):
        private_document = self._document(self.case_a)
        visible_document = self._document(
            self.case_a,
            Document.Visibility.CLIENT_VISIBLE,
        )
        other_client_document = self._document(
            self.case_b,
            Document.Visibility.CLIENT_VISIBLE,
        )

        documents = list(
            list_case_documents_for_client(
                identity=self.client_identity_a,
                case_id=self.case_a.pk,
            )
        )
        self.assertEqual([document.pk for document in documents], [visible_document.pk])
        with self.assertRaises(Document.DoesNotExist):
            get_document_for_client(
                identity=self.client_identity_a,
                document_id=private_document.pk,
            )
        with self.assertRaises(Document.DoesNotExist):
            get_document_for_client(
                identity=self.client_identity_a,
                document_id=other_client_document.pk,
            )

    def test_visibility_changes_are_audited_and_invalid_values_fail_closed(self):
        document = self._document(self.case_a)

        change_document_visibility(
            identity=self.lawyer_identity,
            document_id=document.pk,
            visibility=Document.Visibility.CLIENT_VISIBLE,
        )
        self.assertEqual(
            AccessAudit.objects.filter(
                document=document,
                action=AccessAudit.Action.VISIBILITY_CHANGED,
            ).count(),
            1,
        )
        Document.objects.filter(pk=document.pk).update(visibility="unexpected")
        with self.assertRaises(Document.DoesNotExist):
            get_document_for_client(
                identity=self.client_identity_a,
                document_id=document.pk,
            )

    def test_trash_restore_expiration_does_not_delete_document_or_version(self):
        document = self._document(self.case_a)
        trashed = trash_document(
            identity=self.lawyer_identity,
            document_id=document.pk,
        )
        entry = TrashEntry.objects.get(document=document)

        with self.assertRaises(TrashRecoveryExpired):
            restore_document(
                identity=self.lawyer_identity,
                document_id=document.pk,
                now=entry.trashed_at + timedelta(days=30),
            )

        trashed.refresh_from_db()
        self.assertEqual(trashed.status, Document.Status.TRASHED)
        self.assertTrue(DocumentVersion.objects.filter(document=document).exists())
        self.assertTrue(TrashEntry.objects.filter(pk=entry.pk).exists())

        restored = restore_document(
            identity=self.lawyer_identity,
            document_id=document.pk,
            now=entry.trashed_at + timedelta(days=29),
        )
        self.assertEqual(restored.status, Document.Status.ACTIVE)
        self.assertIsNotNone(TrashEntry.objects.get(pk=entry.pk).restored_at)

    def test_client_cannot_call_lawyer_archive_operations(self):
        document = self._document(self.case_a)

        with self.assertRaises(PermissionDenied):
            change_document_visibility(
                identity=self.client_identity_a,
                document_id=document.pk,
                visibility=Document.Visibility.CLIENT_VISIBLE,
            )

    def test_archive_migration_reverse_guard_preserves_encrypted_state(self):
        document = self._document(self.case_a)
        version = document.versions.get(version_number=1)
        migration = import_module(
            "apps.archive.migrations.0003_archive_encrypted_versions"
        )

        migration._prevent_reverse_after_encrypted_content(django_apps, None)
        version.storage_state = DocumentVersion.StorageState.PENDING
        version.wrapped_dek = b"wrapped-test-key"
        version.save(update_fields=("storage_state", "wrapped_dek"))

        with self.assertRaisesRegex(RuntimeError, "paired database"):
            migration._prevent_reverse_after_encrypted_content(django_apps, None)

    def test_upload_requires_archive_key_and_download_fails_closed(self):
        with tempfile.TemporaryDirectory() as root:
            with override_settings(
                ARCHIVE_STORAGE_ROOT=root,
                ARCHIVE_ENCRYPTION_KEYS="",
                ARCHIVE_ACTIVE_KEY_VERSION="1",
            ):
                with self.assertRaises(ArchiveEncryptionUnavailable):
                    upload_document(
                        identity=self.lawyer_identity,
                        case_id=self.case_a.pk,
                        uploaded_file=SimpleUploadedFile(
                            "private.pdf",
                            _pdf_bytes(),
                            content_type="application/pdf",
                        ),
                    )
        self.assertFalse(Document.objects.filter(case=self.case_a).exists())
        document = self._document(
            self.case_a,
            Document.Visibility.CLIENT_VISIBLE,
        )
        with self.assertRaises(ArchiveStorageUnavailable):
            download_client_document(
                identity=self.client_identity_a,
                document_id=document.pk,
            )

    def _authenticated_lawyer_web_client(self):
        client = Client()
        client.force_login(self.lawyer)
        session = client.session
        session["lawyer_mfa_user_id"] = str(self.lawyer.pk)
        session.save()
        return client

    def test_upload_endpoint_encrypts_private_staging_and_sanitizes_filename(self):
        content = _pdf_bytes()
        with tempfile.TemporaryDirectory() as root:
            with override_settings(
                ARCHIVE_STORAGE_ROOT=root,
                ARCHIVE_ENCRYPTION_KEYS=_ARCHIVE_KEYRING,
                ARCHIVE_ACTIVE_KEY_VERSION="1",
                ARCHIVE_STAGING_QUOTA_BYTES=512 * 1024 * 1024,
                SECRET_KEY="django-test-secret-not-a-key",
                TOTP_ENCRYPTION_KEYS="",
                TOTP_ENCRYPTION_KEY="",
            ):
                response = self._authenticated_lawyer_web_client().post(
                    reverse(
                        "archive_panel:document_upload",
                        kwargs={"case_id": self.case_a.pk},
                    ),
                    {
                        "file": SimpleUploadedFile(
                            "..\\private.pdf",
                            content,
                            content_type="application/pdf",
                        )
                    },
                )
                self.assertEqual(response.status_code, 302)
                document = Document.objects.get(case=self.case_a)
                version = document.current_version
                self.assertEqual(version.original_name, "private.pdf")
                ciphertext_path = Path(root) / (version.storage_id.hex + ".lawarc")
                self.assertTrue(ciphertext_path.is_file())
                self.assertNotEqual(ciphertext_path.read_bytes(), content)
                self.assertFalse(
                    list((Path(root) / "staging" / "uploads").glob("*.upload"))
                )
                self.assertFalse(
                    list((Path(root) / "staging" / "uploads").glob("*.lock"))
                )

                download = download_document(
                    identity=self.lawyer_identity,
                    document_id=document.pk,
                )
                try:
                    self.assertEqual(download.plaintext.path.read_bytes(), content)
                finally:
                    download.close()

    def test_upload_handler_rejects_oversize_before_archive_storage(self):
        with tempfile.TemporaryDirectory() as root:
            with override_settings(
                ARCHIVE_STORAGE_ROOT=root,
                ARCHIVE_MAX_UPLOAD_BYTES=10,
            ):
                response = self._authenticated_lawyer_web_client().post(
                    reverse(
                        "archive_panel:document_upload",
                        kwargs={"case_id": self.case_a.pk},
                    ),
                    {
                        "file": SimpleUploadedFile(
                            "too-large.pdf",
                            b"x" * 11,
                            content_type="application/pdf",
                        )
                    },
                )
                self.assertEqual(response.status_code, 413, response.content.decode())
                self.assertFalse(Document.objects.filter(case=self.case_a).exists())
                upload_root = Path(root) / "staging" / "uploads"
                self.assertFalse(list(upload_root.glob("*.upload")))

    def test_upload_handler_accepts_exact_limit_and_rejects_one_byte_over(self):
        limit = settings.ARCHIVE_MAX_UPLOAD_BYTES
        self.assertEqual(limit, 104_857_600)
        chunk = b"x" * (1024 * 1024)

        with tempfile.TemporaryDirectory() as root:
            with override_settings(ARCHIVE_STORAGE_ROOT=root):
                upload_root = Path(root) / "staging" / "uploads"
                for exceeds_limit in (False, True):
                    with self.subTest(exceeds_limit=exceeds_limit):
                        request = SimpleNamespace(
                            path_info=f"/Panel/Cases/{self.case_a.pk}/files/upload/",
                            user=self.lawyer,
                            session={"lawyer_mfa_user_id": str(self.lawyer.pk)},
                        )
                        handler = PrivateArchiveUploadHandler(request)
                        handler.new_file(
                            "file",
                            "boundary.pdf",
                            "application/pdf",
                            None,
                        )
                        disk_file = handler._file
                        sink = _CountingUploadSink()
                        handler._file = sink
                        disk_file.close()

                        for start in range(0, limit, len(chunk)):
                            handler.receive_data_chunk(chunk, start)

                        self.assertEqual(sink.bytes_written, limit)
                        if exceeds_limit:
                            with self.assertRaises(StopUpload):
                                handler.receive_data_chunk(b"x", limit)
                            self.assertEqual(
                                request.archive_upload_error,
                                "upload_too_large",
                            )
                            self.assertTrue(sink.closed)
                        else:
                            uploaded_file = handler.file_complete(limit)
                            self.assertEqual(uploaded_file.size, limit)
                            uploaded_file.close()
                            self.assertTrue(sink.closed)

                        self.assertEqual(list(upload_root.iterdir()), [])

    def test_interrupted_upload_discards_partial_private_plaintext(self):
        with tempfile.TemporaryDirectory() as root:
            with override_settings(ARCHIVE_STORAGE_ROOT=root):
                request = SimpleNamespace(
                    path_info=f"/Panel/Cases/{self.case_a.pk}/files/upload/",
                    user=self.lawyer,
                    session={"lawyer_mfa_user_id": str(self.lawyer.pk)},
                )
                handler = PrivateArchiveUploadHandler(request)
                handler.new_file(
                    "file",
                    "interrupted.pdf",
                    "application/pdf",
                    None,
                )
                handler.receive_data_chunk(b"partial plaintext", 0)
                partial_path = handler._path
                handler._file.flush()
                self.assertEqual(partial_path.read_bytes(), b"partial plaintext")

                handler.upload_interrupted()

                self.assertEqual(request.archive_upload_error, "upload_interrupted")
                self.assertFalse(partial_path.exists())
                self.assertEqual(
                    list((Path(root) / "staging" / "uploads").iterdir()),
                    [],
                )

    def test_multiple_file_parts_are_rejected_and_first_staging_file_is_removed(self):
        with tempfile.TemporaryDirectory() as root:
            with override_settings(ARCHIVE_STORAGE_ROOT=root):
                client = self._authenticated_lawyer_web_client()
                response = client.post(
                    reverse(
                        "archive_panel:document_upload",
                        kwargs={"case_id": self.case_a.pk},
                    ),
                    {
                        "file": [
                            SimpleUploadedFile(
                                "first.pdf",
                                _pdf_bytes(),
                                content_type="application/pdf",
                            ),
                            SimpleUploadedFile(
                                "second.pdf",
                                _pdf_bytes(),
                                content_type="application/pdf",
                            ),
                        ]
                    },
                )

                self.assertEqual(response.status_code, 400)
                self.assertFalse(
                    Document.objects.filter(case=self.case_a).exists()
                )
                upload_root = Path(root) / "staging" / "uploads"
                self.assertFalse(upload_root.exists() and any(upload_root.iterdir()))

    def test_upload_requires_authentication_mfa_and_csrf(self):
        upload_url = reverse(
            "archive_panel:document_upload",
            kwargs={"case_id": self.case_a.pk},
        )
        upload = {"file": SimpleUploadedFile("auth.pdf", _pdf_bytes())}
        with tempfile.TemporaryDirectory() as root:
            with override_settings(ARCHIVE_STORAGE_ROOT=root):
                anonymous_response = Client().post(upload_url, upload)
                self.assertEqual(anonymous_response.status_code, 302)

                no_mfa_client = Client()
                no_mfa_client.force_login(self.lawyer)
                no_mfa_response = no_mfa_client.post(upload_url, upload)
                self.assertEqual(no_mfa_response.status_code, 302)

                csrf_client = Client(enforce_csrf_checks=True)
                csrf_client.force_login(self.lawyer)
                session = csrf_client.session
                session["lawyer_mfa_user_id"] = str(self.lawyer.pk)
                session.save()
                csrf_response = csrf_client.post(upload_url, upload)
                self.assertEqual(csrf_response.status_code, 403)

                self.assertFalse(
                    Document.objects.filter(case=self.case_a).exists()
                )
                upload_root = Path(root) / "staging" / "uploads"
                self.assertFalse(upload_root.exists() and any(upload_root.iterdir()))

    def test_oversized_request_fields_do_not_leave_uploaded_plaintext(self):
        with tempfile.TemporaryDirectory() as root:
            with override_settings(
                ARCHIVE_STORAGE_ROOT=root,
                DATA_UPLOAD_MAX_MEMORY_SIZE=16,
            ):
                response = self._authenticated_lawyer_web_client().post(
                    reverse(
                        "archive_panel:document_upload",
                        kwargs={"case_id": self.case_a.pk},
                    ),
                    {
                        "file": SimpleUploadedFile("bounded.pdf", _pdf_bytes()),
                        "extra": "x" * 17,
                    },
                )

                self.assertEqual(response.status_code, 400)
                self.assertFalse(
                    Document.objects.filter(case=self.case_a).exists()
                )
                self.assertEqual(
                    list((Path(root) / "staging" / "uploads").iterdir()),
                    [],
                )

    def test_encryption_and_promotion_failures_preserve_current_version(self):
        content = _pdf_bytes()
        with tempfile.TemporaryDirectory() as root:
            with override_settings(
                ARCHIVE_STORAGE_ROOT=root,
                ARCHIVE_ENCRYPTION_KEYS=_ARCHIVE_KEYRING,
                ARCHIVE_ACTIVE_KEY_VERSION="1",
                ARCHIVE_STAGING_QUOTA_BYTES=512 * 1024 * 1024,
                SECRET_KEY="django-test-secret-not-a-key",
                TOTP_ENCRYPTION_KEYS="",
                TOTP_ENCRYPTION_KEY="",
            ):
                first = _store_validated_upload(
                    identity=self.lawyer_identity,
                    case_id=self.case_a.pk,
                    uploaded_file=io.BytesIO(content),
                    validated_metadata={
                        "original_name": "current.pdf",
                        "file_size": len(content),
                        "detected_mime": "application/pdf",
                    },
                )
                document = Document.objects.get(pk=first.document_id)
                version_upload_url = reverse(
                    "archive_panel:document_version_upload",
                    kwargs={"document_id": document.pk},
                )
                client = self._authenticated_lawyer_web_client()

                failures = (
                    (
                        "encryption",
                        patch(
                            "apps.archive.services.encrypt_stream",
                            side_effect=ArchiveIntegrityError(
                                "synthetic encryption failure"
                            ),
                        ),
                    ),
                    (
                        "promotion",
                        patch(
                            "apps.archive.storage.os.replace",
                            side_effect=OSError("synthetic promotion failure"),
                        ),
                    ),
                )
                for name, failure_patch in failures:
                    with self.subTest(stage=name), failure_patch:
                        response = client.post(
                            version_upload_url,
                            {
                                "file": SimpleUploadedFile(
                                    f"{name}.pdf",
                                    content,
                                    content_type="application/pdf",
                                )
                            },
                        )
                        self.assertEqual(response.status_code, 503)
                        document.refresh_from_db()
                        self.assertEqual(document.current_version_id, first.pk)
                        pending = DocumentVersion.objects.filter(
                            document=document,
                            storage_state=DocumentVersion.StorageState.PENDING,
                        ).latest("uploaded_at")
                        self.assertFalse(
                            (Path(root) / (pending.storage_id.hex + ".lawarc")).exists()
                        )
                        self.assertFalse(
                            (
                                Path(root)
                                / ("." + pending.storage_id.hex + ".pending")
                            ).exists()
                        )
                        self.assertEqual(
                            list((Path(root) / "staging" / "uploads").iterdir()),
                            [],
                        )

                self.assertTrue(
                    (Path(root) / (first.storage_id.hex + ".lawarc")).is_file()
                )

    def test_invalid_upload_is_cleaned_and_client_upload_is_forbidden(self):
        with tempfile.TemporaryDirectory() as root:
            with override_settings(ARCHIVE_STORAGE_ROOT=root):
                client = self._authenticated_lawyer_web_client()
                response = client.post(
                    reverse(
                        "archive_panel:document_upload",
                        kwargs={"case_id": self.case_a.pk},
                    ),
                    {
                        "file": SimpleUploadedFile(
                            "bad.exe",
                            b"not allowed",
                            content_type="application/octet-stream",
                        )
                    },
                )
                self.assertEqual(response.status_code, 400)
                upload_root = Path(root) / "staging" / "uploads"
                self.assertFalse(list(upload_root.glob("*.upload")))
                self.assertFalse(list(upload_root.glob("*.lock")))

                client_user = Client()
                client_user.force_login(self.client_a)
                response = client_user.post(
                    reverse(
                        "archive_panel:document_upload",
                        kwargs={"case_id": self.case_a.pk},
                    ),
                    {"file": SimpleUploadedFile("client.pdf", _pdf_bytes())},
                )
                self.assertEqual(response.status_code, 403)
                self.assertFalse(Document.objects.filter(case=self.case_a).exists())

    def test_startup_cleanup_removes_abandoned_private_upload(self):
        with tempfile.TemporaryDirectory() as root:
            upload_root = Path(root) / "staging" / "uploads"
            upload_root.mkdir(parents=True)
            partial = upload_root / ".archive-upload-abandoned.upload"
            lock = upload_root / ".archive-upload-abandoned.lock"
            partial.write_bytes(b"partial plaintext")
            lock.touch()

            with override_settings(ARCHIVE_STORAGE_ROOT=root):
                cleanup_incomplete_uploads()

            self.assertFalse(partial.exists())
            self.assertFalse(lock.exists())

    def test_uploading_new_version_preserves_old_content_and_restore_audit(self):
        first_content = _pdf_bytes(pages=1)
        second_content = _pdf_bytes(pages=2)
        with tempfile.TemporaryDirectory() as root:
            with override_settings(
                ARCHIVE_STORAGE_ROOT=root,
                ARCHIVE_ENCRYPTION_KEYS=_ARCHIVE_KEYRING,
                ARCHIVE_ACTIVE_KEY_VERSION="1",
                ARCHIVE_STAGING_QUOTA_BYTES=512 * 1024 * 1024,
                SECRET_KEY="django-test-secret-not-a-key",
                TOTP_ENCRYPTION_KEYS="",
                TOTP_ENCRYPTION_KEY="",
            ):
                client = self._authenticated_lawyer_web_client()
                response = client.post(
                    reverse(
                        "archive_panel:document_upload",
                        kwargs={"case_id": self.case_a.pk},
                    ),
                    {"file": SimpleUploadedFile("first.pdf", first_content)},
                )
                self.assertEqual(response.status_code, 302)
                document = Document.objects.get(case=self.case_a)
                first_version = document.current_version

                response = client.post(
                    reverse(
                        "archive_panel:document_version_upload",
                        kwargs={"document_id": document.pk},
                    ),
                    {"file": SimpleUploadedFile("second.pdf", second_content)},
                )
                self.assertEqual(response.status_code, 302)
                document.refresh_from_db()
                versions = list(
                    document.versions.order_by("version_number")
                )
                self.assertEqual(len(versions), 2)
                self.assertEqual(document.current_version_id, versions[1].pk)

                current = download_document(
                    identity=self.lawyer_identity,
                    document_id=document.pk,
                )
                try:
                    self.assertEqual(
                        current.plaintext.path.read_bytes(),
                        second_content,
                    )
                finally:
                    current.close()

                restored = restore_document_version(
                    identity=self.lawyer_identity,
                    document_id=document.pk,
                    version_id=first_version.pk,
                )
                self.assertEqual(restored.current_version_id, first_version.pk)
                old_content = download_document(
                    identity=self.lawyer_identity,
                    document_id=document.pk,
                )
                try:
                    self.assertEqual(
                        old_content.plaintext.path.read_bytes(),
                        first_content,
                    )
                finally:
                    old_content.close()
                self.assertEqual(
                    document.versions.count(),
                    2,
                )
                self.assertTrue(
                    AccessAudit.objects.filter(
                        document=document,
                        action=AccessAudit.Action.VERSION_RESTORED,
                    ).exists()
                )

    def test_archive_pages_enforce_visibility_and_render_metadata_only(self):
        document = self._document(
            self.case_a,
            Document.Visibility.CLIENT_VISIBLE,
        )
        lawyer_client = Client()
        lawyer_client.force_login(self.lawyer)
        session = lawyer_client.session
        session["lawyer_mfa_user_id"] = str(self.lawyer.pk)
        session.save()

        lawyer_response = lawyer_client.get(
            reverse(
                "archive_panel:case_documents",
                kwargs={"case_id": self.case_a.pk},
            )
        )
        self.assertEqual(lawyer_response.status_code, 200)
        self.assertContains(lawyer_response, document.original_name)
        self.assertContains(lawyer_response, "بررسی ساختاری سبک")

        client = Client()
        client.force_login(self.client_a)
        client_response = client.get(
            reverse(
                "archive_client:client_case_documents",
                kwargs={"case_id": self.case_a.pk},
            )
        )
        self.assertEqual(client_response.status_code, 200)
        self.assertContains(client_response, document.original_name)

        detail_response = client.get(
            reverse(
                "archive_client:client_document_detail",
                kwargs={"document_id": document.pk},
            )
        )
        self.assertEqual(detail_response.status_code, 200)
        self.assertTrue(
            AccessAudit.objects.filter(
                document=document,
                actor_id=self.client_a.pk,
                action=AccessAudit.Action.VIEW,
            ).exists()
        )
        download_response = client.post(
            reverse(
                "archive_client:client_document_download",
                kwargs={"document_id": document.pk},
            )
        )
        self.assertEqual(download_response.status_code, 503)

    def test_encrypted_versions_download_restore_and_rotate_without_overwrite(self):
        content_v1 = b"first encrypted version"
        content_v2 = b"second encrypted version"
        with tempfile.TemporaryDirectory() as root:
            with override_settings(
                ARCHIVE_STORAGE_ROOT=root,
                ARCHIVE_ENCRYPTION_KEYS=_ARCHIVE_KEYRING,
                ARCHIVE_ACTIVE_KEY_VERSION="1",
                ARCHIVE_STAGING_QUOTA_BYTES=512 * 1024 * 1024,
                SECRET_KEY="django-test-secret-not-a-key",
                TOTP_ENCRYPTION_KEYS="",
                TOTP_ENCRYPTION_KEY="",
            ):
                first = _store_validated_upload(
                    identity=self.lawyer_identity,
                    case_id=self.case_a.pk,
                    uploaded_file=io.BytesIO(content_v1),
                    validated_metadata={
                        "original_name": "first.pdf",
                        "file_size": len(content_v1),
                        "detected_mime": "application/pdf",
                    },
                )
                document = Document.objects.get(pk=first.document_id)
                self.assertEqual(document.current_version_id, first.pk)
                first_path = (
                    Path(root) / (first.storage_id.hex + ".lawarc")
                )
                self.assertNotEqual(first_path.read_bytes(), content_v1)

                second = _add_document_version(
                    identity=self.lawyer_identity,
                    document_id=document.pk,
                    uploaded_file=io.BytesIO(content_v2),
                    validated_metadata={
                        "original_name": "second.pdf",
                        "file_size": len(content_v2),
                        "detected_mime": "application/pdf",
                    },
                )
                document.refresh_from_db()
                self.assertEqual(document.current_version_id, second.pk)
                self.assertTrue(first_path.exists())
                second_path = Path(root) / (second.storage_id.hex + ".lawarc")
                self.assertTrue(second_path.exists())
                legacy_data_key = unwrap_data_key(
                    first.wrapped_dek,
                    first.key_version,
                    document_id=first.document_id,
                    version_id=first.pk,
                    key_wrap_version=first.key_wrap_version,
                )
                first.wrapped_dek = aes_key_wrap(
                    base64.b64decode(_ARCHIVE_KEY_1),
                    legacy_data_key,
                )
                first.key_wrap_version = LEGACY_DEK_WRAP_AES_KW
                first.save(update_fields=("wrapped_dek", "key_wrap_version"))

                current_download = download_document(
                    identity=self.lawyer_identity,
                    document_id=document.pk,
                )
                try:
                    self.assertEqual(
                        current_download.plaintext.path.read_bytes(),
                        content_v2,
                    )
                finally:
                    current_download.close()

                output = io.StringIO()
                with self.assertRaises(CommandError):
                    call_command("rotate_archive_key", stdout=output)
                first.refresh_from_db()
                self.assertEqual(first.key_version, 1)

                with override_settings(ARCHIVE_ACTIVE_KEY_VERSION="2"):
                    from apps.archive.crypto import rewrap_data_key

                    attempts = 0

                    def fail_after_one_rewrap(*args, **kwargs):
                        nonlocal attempts
                        attempts += 1
                        if attempts == 2:
                            raise ArchiveIntegrityError("test interruption")
                        return rewrap_data_key(*args, **kwargs)

                    with patch(
                        "apps.archive.management.commands.rotate_archive_key.rewrap_data_key",
                        side_effect=fail_after_one_rewrap,
                    ):
                        with self.assertRaises(CommandError):
                            call_command(
                                "rotate_archive_key",
                                backup_verified=True,
                                stdout=output,
                            )
                    first.refresh_from_db()
                    second.refresh_from_db()
                    self.assertEqual(
                        {first.key_version, second.key_version},
                        {1, 2},
                    )

                    call_command(
                        "rotate_archive_key",
                        backup_verified=True,
                        stdout=output,
                    )
                    first.refresh_from_db()
                    second.refresh_from_db()
                    self.assertEqual(first.key_version, 2)
                    self.assertEqual(second.key_version, 2)
                    self.assertEqual(first.key_wrap_version, 2)
                    self.assertEqual(second.key_wrap_version, 2)
                    restore_document_version(
                        identity=self.lawyer_identity,
                        document_id=document.pk,
                        version_id=first.pk,
                    )

                document.refresh_from_db()
                self.assertEqual(document.current_version_id, first.pk)
                self.assertEqual(document.original_name, "first.pdf")
                first.refresh_from_db()
                second.refresh_from_db()
                self.assertEqual(first.original_name, "first.pdf")
                self.assertEqual(first.file_size, len(content_v1))
                self.assertEqual(first.detected_mime, "application/pdf")
                self.assertEqual(
                    first.sha256,
                    hashlib.sha256(content_v1).hexdigest(),
                )
                self.assertEqual(second.original_name, "second.pdf")
                self.assertTrue(DocumentVersion.objects.filter(pk=second.pk).exists())
                self.assertTrue(first_path.exists())
                self.assertTrue(second_path.exists())
                restore_audit = AccessAudit.objects.get(
                    document=document,
                    action=AccessAudit.Action.VERSION_RESTORED,
                )
                self.assertEqual(
                    restore_audit.details,
                    {"version_number": first.version_number},
                )

                with patch(
                    "apps.archive.services.AccessAudit.objects.create",
                    side_effect=RuntimeError("test audit failure"),
                ):
                    with self.assertRaisesRegex(RuntimeError, "test audit failure"):
                        restore_document_version(
                            identity=self.lawyer_identity,
                            document_id=document.pk,
                            version_id=second.pk,
                        )
                document.refresh_from_db()
                self.assertEqual(document.current_version_id, first.pk)
                self.assertEqual(
                    AccessAudit.objects.filter(
                        document=document,
                        action=AccessAudit.Action.VERSION_RESTORED,
                    ).count(),
                    1,
                )

                restored = download_document(
                    identity=self.lawyer_identity,
                    document_id=document.pk,
                )
                try:
                    self.assertEqual(
                        restored.plaintext.path.read_bytes(),
                        content_v1,
                    )
                finally:
                    restored.close()

                first.storage_state = DocumentVersion.StorageState.PENDING
                first.sha256 = ""
                first.save(update_fields=("storage_state", "sha256"))
                from apps.archive.services import reconcile_pending_version

                self.assertTrue(reconcile_pending_version(first))
                first.refresh_from_db()
                self.assertEqual(first.storage_state, DocumentVersion.StorageState.READY)

    def test_client_download_requires_ownership_and_visible_classification(self):
        content = b"visible to the owning client only"
        with tempfile.TemporaryDirectory() as root:
            with override_settings(
                ARCHIVE_STORAGE_ROOT=root,
                ARCHIVE_ENCRYPTION_KEYS=_ARCHIVE_KEYRING,
                ARCHIVE_ACTIVE_KEY_VERSION="1",
                ARCHIVE_STAGING_QUOTA_BYTES=512 * 1024 * 1024,
                SECRET_KEY="django-test-secret-not-a-key",
                TOTP_ENCRYPTION_KEYS="",
                TOTP_ENCRYPTION_KEY="",
            ):
                version = _store_validated_upload(
                    identity=self.lawyer_identity,
                    case_id=self.case_a.pk,
                    uploaded_file=io.BytesIO(content),
                    validated_metadata={
                        "original_name": "client.pdf",
                        "file_size": len(content),
                        "detected_mime": "application/pdf",
                    },
                )
                document = Document.objects.get(pk=version.document_id)
                document.visibility = Document.Visibility.CLIENT_VISIBLE
                document.save(update_fields=("visibility",))

                client_download = download_client_document(
                    identity=self.client_identity_a,
                    document_id=document.pk,
                )
                try:
                    self.assertEqual(
                        client_download.plaintext.path.read_bytes(),
                        content,
                    )
                finally:
                    client_download.close()

                with self.assertRaises(Document.DoesNotExist):
                    download_client_document(
                        identity=self.client_identity_b,
                        document_id=document.pk,
                    )

    def test_download_fails_closed_on_ciphertext_corruption_and_missing_key(self):
        content = b"integrity protected file"
        with tempfile.TemporaryDirectory() as root:
            with override_settings(
                ARCHIVE_STORAGE_ROOT=root,
                ARCHIVE_ENCRYPTION_KEYS=_ARCHIVE_KEYRING,
                ARCHIVE_ACTIVE_KEY_VERSION="1",
                ARCHIVE_STAGING_QUOTA_BYTES=512 * 1024 * 1024,
                SECRET_KEY="django-test-secret-not-a-key",
                TOTP_ENCRYPTION_KEYS="",
                TOTP_ENCRYPTION_KEY="",
            ):
                version = _store_validated_upload(
                    identity=self.lawyer_identity,
                    case_id=self.case_a.pk,
                    uploaded_file=io.BytesIO(content),
                    validated_metadata={
                        "original_name": "integrity.pdf",
                        "file_size": len(content),
                        "detected_mime": "application/pdf",
                    },
                )
                ciphertext_path = (
                    Path(root) / (version.storage_id.hex + ".lawarc")
                )
                ciphertext = bytearray(ciphertext_path.read_bytes())
                ciphertext[-1] ^= 0x01
                ciphertext_path.write_bytes(ciphertext)
                with self.assertRaises(ArchiveIntegrityError):
                    download_document(
                        identity=self.lawyer_identity,
                        document_id=version.document_id,
                    )

            with override_settings(
                ARCHIVE_STORAGE_ROOT=root,
                ARCHIVE_ENCRYPTION_KEYS=json.dumps({"2": _ARCHIVE_KEY_2}),
                ARCHIVE_ACTIVE_KEY_VERSION="2",
                ARCHIVE_STAGING_QUOTA_BYTES=512 * 1024 * 1024,
                SECRET_KEY="django-test-secret-not-a-key",
                TOTP_ENCRYPTION_KEYS="",
                TOTP_ENCRYPTION_KEY="",
            ):
                with self.assertRaises(ArchiveStorageUnavailable):
                    download_document(
                        identity=self.lawyer_identity,
                        document_id=version.document_id,
                    )


class ArchiveClientHttpTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.lawyer = User.objects.create_superuser(
            mobile="09127777771",
            password="Secure-test-Password-837!",
        )
        self.client_a = User.objects.create_user(mobile="09127777772")
        self.client_b = User.objects.create_user(mobile="09127777773")
        self.profile_a = ClientProfile.objects.create(
            user=self.client_a,
            full_name="موکل یک",
        )
        self.profile_b = ClientProfile.objects.create(
            user=self.client_b,
            full_name="موکل دو",
        )
        self.lawyer_identity = get_authenticated_lawyer_identity(self.lawyer)
        self.case_type = CaseListValue.objects.create(
            kind=CaseListValue.Kind.TYPE,
            label="حقوقی",
        )
        self.stage = CaseListValue.objects.create(
            kind=CaseListValue.Kind.STAGE,
            label="بدوی",
        )
        self.case_a = self._create_case(self.profile_a)
        self.case_b = self._create_case(self.profile_b)

    def _create_case(self, profile):
        reference = resolve_case_client_profile(
            profile.pk,
            identity=self.lawyer_identity,
        )
        return create_case(
            identity=self.lawyer_identity,
            client_profile_reference=reference,
            title=f"پروندهٔ {profile.full_name}",
            case_type_id=self.case_type.pk,
            stage_id=self.stage.pk,
            opened_on=date(2025, 3, 21),
        )

    def test_client_http_archive_routes_hide_private_other_and_missing_documents(self):
        content = _pdf_bytes()
        with tempfile.TemporaryDirectory() as root:
            with override_settings(
                ARCHIVE_STORAGE_ROOT=root,
                ARCHIVE_ENCRYPTION_KEYS=_ARCHIVE_KEYRING,
                ARCHIVE_ACTIVE_KEY_VERSION="1",
                ARCHIVE_STAGING_QUOTA_BYTES=512 * 1024 * 1024,
                SECRET_KEY="django-test-secret-not-a-key",
                TOTP_ENCRYPTION_KEYS="",
                TOTP_ENCRYPTION_KEY="",
                SECURE_CONTENT_TYPE_NOSNIFF=True,
            ):
                def create_document(case, name, visibility):
                    version = _store_validated_upload(
                        identity=self.lawyer_identity,
                        case_id=case.pk,
                        uploaded_file=io.BytesIO(content),
                        validated_metadata={
                            "original_name": name,
                            "file_size": len(content),
                            "detected_mime": "application/pdf",
                        },
                    )
                    document = Document.objects.get(pk=version.document_id)
                    document.visibility = visibility
                    document.save(update_fields=("visibility",))
                    return document

                own_visible = create_document(
                    self.case_a,
                    "own-visible.pdf",
                    Document.Visibility.CLIENT_VISIBLE,
                )
                own_private = create_document(
                    self.case_a,
                    "own-private.pdf",
                    Document.Visibility.LAWYER_PRIVATE,
                )
                other_visible = create_document(
                    self.case_b,
                    "other-visible.pdf",
                    Document.Visibility.CLIENT_VISIBLE,
                )
                other_private = create_document(
                    self.case_b,
                    "other-private.pdf",
                    Document.Visibility.LAWYER_PRIVATE,
                )
                missing_id = uuid.uuid4()
                client = Client()
                client.force_login(self.client_a)

                listing = client.get(
                    reverse(
                        "archive_client:client_case_documents",
                        kwargs={"case_id": self.case_a.pk},
                    )
                )
                self.assertEqual(listing.status_code, 200)
                self.assertContains(listing, own_visible.original_name)
                self.assertNotContains(listing, own_private.original_name)
                self.assertNotContains(listing, other_visible.original_name)
                self.assertNotContains(listing, other_private.original_name)

                for document in (own_private, other_visible, other_private):
                    with self.subTest(detail_document=document.original_name):
                        response = client.get(
                            reverse(
                                "archive_client:client_document_detail",
                                kwargs={"document_id": document.pk},
                            )
                        )
                        self.assertEqual(response.status_code, 404)
                        self.assertNotIn(
                            document.original_name.encode(),
                            response.content,
                        )
                self.assertEqual(
                    client.get(
                        reverse(
                            "archive_client:client_document_detail",
                            kwargs={"document_id": missing_id},
                        )
                    ).status_code,
                    404,
                )
                self.assertEqual(
                    client.get(
                        reverse(
                            "archive_client:client_document_detail",
                            kwargs={"document_id": own_visible.pk},
                        )
                    ).status_code,
                    200,
                )

                for case_id in (self.case_b.pk, uuid.uuid4()):
                    with self.subTest(case_id=case_id):
                        response = client.get(
                            reverse(
                                "archive_client:client_case_documents",
                                kwargs={"case_id": case_id},
                            )
                        )
                        self.assertEqual(response.status_code, 404)

                for document in (own_private, other_visible, other_private):
                    with self.subTest(download_document=document.original_name):
                        response = client.post(
                            reverse(
                                "archive_client:client_document_download",
                                kwargs={"document_id": document.pk},
                            )
                        )
                        self.assertEqual(response.status_code, 404)
                        self.assertNotIn(
                            document.original_name.encode(),
                            response.content,
                        )
                self.assertEqual(
                    client.post(
                        reverse(
                            "archive_client:client_document_download",
                            kwargs={"document_id": missing_id},
                        )
                    ).status_code,
                    404,
                )
                self.assertEqual(
                    client.post(
                        reverse(
                            "archive_panel:document_download",
                            kwargs={"document_id": own_visible.pk},
                        )
                    ).status_code,
                    403,
                )

                download = client.post(
                    reverse(
                        "archive_client:client_document_download",
                        kwargs={"document_id": own_visible.pk},
                    )
                )
                self.assertEqual(download.status_code, 200)
                self.assertIn("attachment", download["Content-Disposition"])
                self.assertEqual(download["X-Content-Type-Options"], "nosniff")
                try:
                    self.assertEqual(
                        b"".join(download.streaming_content),
                        content,
                    )
                finally:
                    download.close()


class ArchiveAtomicityTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.lawyer = User.objects.create_superuser(
            mobile="09128888881",
            password="Secure-test-Password-837!",
        )
        self.identity = get_authenticated_lawyer_identity(self.lawyer)
        client_user = User.objects.create_user(mobile="09128888882")
        profile = ClientProfile.objects.create(
            user=client_user,
            full_name="موکل رقابت",
        )
        case_type = CaseListValue.objects.create(
            kind=CaseListValue.Kind.TYPE,
            label="نوع رقابت",
        )
        stage = CaseListValue.objects.create(
            kind=CaseListValue.Kind.STAGE,
            label="مرحله رقابت",
        )
        profile_reference = resolve_case_client_profile(
            profile.pk,
            identity=self.identity,
        )
        case = create_case(
            identity=self.identity,
            client_profile_reference=profile_reference,
            title="پرونده رقابت",
            case_type_id=case_type.pk,
            stage_id=stage.pk,
            opened_on=date(2025, 3, 21),
        )
        self.document = Document.objects.create(
            case=case,
            original_name="race.pdf",
        )

    def _run_concurrently(self, operation):
        barrier = Barrier(2)

        def run():
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                return operation()
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: run(), range(2)))
        return results

    def test_concurrent_trash_requests_create_one_entry_and_one_audit(self):
        self._run_concurrently(
            lambda: trash_document(
                identity=self.identity,
                document_id=self.document.pk,
            )
        )

        self.document.refresh_from_db()
        self.assertEqual(self.document.status, Document.Status.TRASHED)
        self.assertEqual(TrashEntry.objects.filter(document=self.document).count(), 1)
        self.assertEqual(
            AccessAudit.objects.filter(
                document=self.document,
                action=AccessAudit.Action.TRASHED,
            ).count(),
            1,
        )

    def test_concurrent_restore_requests_record_one_restore(self):
        trash_document(identity=self.identity, document_id=self.document.pk)

        self._run_concurrently(
            lambda: restore_document(
                identity=self.identity,
                document_id=self.document.pk,
            )
        )

        self.document.refresh_from_db()
        self.assertEqual(self.document.status, Document.Status.ACTIVE)
        self.assertEqual(
            TrashEntry.objects.filter(
                document=self.document,
                restored_at__isnull=False,
            ).count(),
            1,
        )
        self.assertEqual(
            AccessAudit.objects.filter(
                document=self.document,
                action=AccessAudit.Action.RESTORED,
            ).count(),
            1,
        )

    def test_concurrent_uploads_allocate_unique_versions_and_keep_highest_current(self):
        metadata = {
            "original_name": "race.pdf",
            "file_size": len(b"version"),
            "detected_mime": "application/pdf",
        }
        with tempfile.TemporaryDirectory() as root:
            with override_settings(
                ARCHIVE_STORAGE_ROOT=root,
                ARCHIVE_ENCRYPTION_KEYS=_ARCHIVE_KEYRING,
                ARCHIVE_ACTIVE_KEY_VERSION="1",
                ARCHIVE_STAGING_QUOTA_BYTES=512 * 1024 * 1024,
                SECRET_KEY="django-test-secret-not-a-key",
                TOTP_ENCRYPTION_KEYS="",
                TOTP_ENCRYPTION_KEY="",
            ):
                initial = _add_document_version(
                    identity=self.identity,
                    document_id=self.document.pk,
                    uploaded_file=io.BytesIO(b"version"),
                    validated_metadata=metadata,
                )
                self.assertEqual(initial.version_number, 1)

                self._run_concurrently(
                    lambda: _add_document_version(
                        identity=self.identity,
                        document_id=self.document.pk,
                        uploaded_file=io.BytesIO(b"version"),
                        validated_metadata=metadata,
                    )
                )

                versions = list(
                    DocumentVersion.objects.filter(
                        document=self.document,
                        storage_state=DocumentVersion.StorageState.READY,
                    ).order_by("version_number")
                )
                self.assertEqual(
                    [version.version_number for version in versions],
                    [1, 2, 3],
                )
                self.document.refresh_from_db()
                self.assertEqual(
                    self.document.current_version.version_number,
                    3,
                )

    def test_http_download_returns_only_fully_verified_attachment_and_cleans_staging(self):
        content = b"verified attachment body"
        with tempfile.TemporaryDirectory() as root:
            with override_settings(
                ARCHIVE_STORAGE_ROOT=root,
                ARCHIVE_ENCRYPTION_KEYS=_ARCHIVE_KEYRING,
                ARCHIVE_ACTIVE_KEY_VERSION="1",
                ARCHIVE_STAGING_QUOTA_BYTES=512 * 1024 * 1024,
                SECRET_KEY="django-test-secret-not-a-key",
                TOTP_ENCRYPTION_KEYS="",
                TOTP_ENCRYPTION_KEY="",
            ):
                _add_document_version(
                    identity=self.identity,
                    document_id=self.document.pk,
                    uploaded_file=io.BytesIO(content),
                    validated_metadata={
                        "original_name": "verified.pdf",
                        "file_size": len(content),
                        "detected_mime": "application/pdf",
                    },
                )
                client = Client()
                client.force_login(self.lawyer)
                session = client.session
                session["lawyer_mfa_user_id"] = str(self.lawyer.pk)
                session.save()

                response = client.post(
                    reverse(
                        "archive_panel:document_download",
                        kwargs={"document_id": self.document.pk},
                    )
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn("attachment", response["Content-Disposition"])
                self.assertEqual(b"".join(response.streaming_content), content)
                self.assertTrue(
                    AccessAudit.objects.filter(
                        document_id=self.document.pk,
                        actor_id=self.lawyer.pk,
                        action=AccessAudit.Action.DOWNLOAD,
                    ).exists()
                )
                response.close()
                self.assertFalse(
                    list((Path(root) / "staging").glob("verified-*.plain"))
                )
