import os
import uuid
from datetime import timedelta, timezone as datetime_timezone
from dataclasses import dataclass

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from apps.accounts.selectors import (
    validate_active_client_identity,
    validate_active_lawyer_identity,
)
from apps.archive.crypto import (
    DEK_WRAP_AES_256_GCM,
    ArchiveIntegrityError,
    ArchiveKeyUnavailable,
    encrypt_stream,
    new_data_key,
)
from apps.archive.models import (
    AccessAudit,
    Document,
    DocumentVersion,
    TrashEntry,
)
from apps.archive.storage import (
    ArchiveStorageUnavailable,
    VerifiedPlaintext,
    ciphertext_exists,
    decrypt_to_staging,
    write_ciphertext,
)
from apps.archive.validation import validate_upload
from apps.cases.services import get_case_for_client, get_case_for_lawyer
from apps.clients.services import get_own_profile

TRASH_RECOVERY_DAYS = 30


class ArchiveEncryptionUnavailable(Exception):
    pass


class TrashRecoveryExpired(Exception):
    pass


class ArchiveMutationConflict(Exception):
    pass


def _trash_recovery_cutoff(now):
    local_now = timezone.localtime(now)
    return (local_now - timedelta(days=TRASH_RECOVERY_DAYS)).astimezone(
        datetime_timezone.utc
    )


def _require_lawyer(identity):
    verified = validate_active_lawyer_identity(identity)
    if verified is None:
        raise PermissionDenied
    return verified


def _require_client(identity):
    verified = validate_active_client_identity(identity)
    if verified is None:
        raise PermissionDenied
    return verified


def list_case_documents_for_lawyer(*, identity, case_id):
    _require_lawyer(identity)
    case = get_case_for_lawyer(identity=identity, case_id=case_id)
    return Document.objects.filter(case=case).prefetch_related("versions")


def list_trash_for_lawyer(*, identity):
    _require_lawyer(identity)
    return TrashEntry.objects.filter(
        document__status=Document.Status.TRASHED,
        restored_at__isnull=True,
    ).select_related("document", "document__case")


def list_case_documents_for_client(*, identity, case_id):
    client = _require_client(identity)
    case = get_case_for_client(identity=client, case_id=case_id)
    return Document.objects.filter(
        case=case,
        status=Document.Status.ACTIVE,
        visibility=Document.Visibility.CLIENT_VISIBLE,
    ).prefetch_related("versions")


def get_document_for_lawyer(*, identity, document_id):
    _require_lawyer(identity)
    return Document.objects.select_related(
        "case",
        "current_version",
    ).get(pk=document_id)


def get_document_for_client(*, identity, document_id):
    client = _require_client(identity)
    profile = get_own_profile(client)
    return Document.objects.select_related(
        "case",
        "current_version",
    ).get(
        pk=document_id,
        case__client_profile_id=profile.pk,
        status=Document.Status.ACTIVE,
        visibility=Document.Visibility.CLIENT_VISIBLE,
    )


def record_document_view(*, identity, document):
    lawyer = _require_lawyer(identity)
    if not isinstance(document, Document):
        raise PermissionDenied
    permitted = Document.objects.filter(pk=document.pk).exists()
    if not permitted:
        raise Document.DoesNotExist
    AccessAudit.objects.create(
        document_id=document.pk,
        actor_id=lawyer.user_id,
        action=AccessAudit.Action.VIEW,
    )


def record_client_document_view(*, identity, document):
    client = _require_client(identity)
    if not isinstance(document, Document):
        raise PermissionDenied
    permitted = Document.objects.filter(
        pk=document.pk,
        case__client_profile__user_id=client.user_id,
        status=Document.Status.ACTIVE,
        visibility=Document.Visibility.CLIENT_VISIBLE,
    ).exists()
    if not permitted:
        raise Document.DoesNotExist
    AccessAudit.objects.create(
        document_id=document.pk,
        actor_id=client.user_id,
        action=AccessAudit.Action.VIEW,
    )


def change_document_visibility(*, identity, document_id, visibility):
    lawyer = _require_lawyer(identity)
    if visibility not in Document.Visibility.values:
        raise ValueError("Invalid document visibility.")
    with transaction.atomic():
        now = timezone.now()
        previous_visibility = None
        for old_visibility in Document.Visibility.values:
            if old_visibility == visibility:
                continue
            changed = Document.objects.filter(
                pk=document_id,
                status=Document.Status.ACTIVE,
                visibility=old_visibility,
            ).update(
                visibility=visibility,
                updated_at=now,
            )
            if changed == 1:
                previous_visibility = old_visibility
                break
        if previous_visibility is None:
            document = Document.objects.get(pk=document_id)
            if document.status != Document.Status.ACTIVE:
                raise ArchiveMutationConflict
            if document.visibility == visibility:
                return document
            changed = Document.objects.filter(
                pk=document_id,
                status=Document.Status.ACTIVE,
                visibility=document.visibility,
            ).update(
                visibility=visibility,
                updated_at=now,
            )
            if changed != 1:
                raise ArchiveMutationConflict
            previous_visibility = "invalid"
        document = Document.objects.get(pk=document_id)
        AccessAudit.objects.create(
            document=document,
            actor_id=lawyer.user_id,
            action=AccessAudit.Action.VISIBILITY_CHANGED,
            details={
                "from": previous_visibility,
                "to": visibility,
            },
        )
    return document


def trash_document(*, identity, document_id):
    lawyer = _require_lawyer(identity)
    with transaction.atomic():
        now = timezone.now()
        changed = Document.objects.filter(
            pk=document_id,
            status=Document.Status.ACTIVE,
        ).update(
            status=Document.Status.TRASHED,
            updated_at=now,
        )
        if changed != 1:
            document = Document.objects.get(pk=document_id)
            if document.status == Document.Status.TRASHED:
                return document
            raise ArchiveMutationConflict
        document = Document.objects.get(pk=document_id)
        TrashEntry.objects.create(
            document=document,
            trashed_by_id=lawyer.user_id,
        )
        AccessAudit.objects.create(
            document=document,
            actor_id=lawyer.user_id,
            action=AccessAudit.Action.TRASHED,
        )
    return document


def restore_document(*, identity, document_id, now=None):
    lawyer = _require_lawyer(identity)
    now = now or timezone.now()
    recovery_cutoff = _trash_recovery_cutoff(now)
    with transaction.atomic():
        entry_updated = TrashEntry.objects.filter(
            document_id=document_id,
            document__status=Document.Status.TRASHED,
            restored_at__isnull=True,
            trashed_at__gt=recovery_cutoff,
        ).update(
            restored_at=now,
            restored_by_id=lawyer.user_id,
        )
        if entry_updated != 1:
            document = Document.objects.get(pk=document_id)
            if document.status == Document.Status.ACTIVE:
                return document
            if document.status != Document.Status.TRASHED:
                raise Document.DoesNotExist
            if TrashEntry.objects.filter(
                document=document,
                restored_at__isnull=True,
                trashed_at__lte=recovery_cutoff,
            ).exists():
                raise TrashRecoveryExpired
            if not TrashEntry.objects.filter(
                document=document,
                restored_at__isnull=True,
            ).exists():
                raise Document.DoesNotExist
            raise ArchiveMutationConflict
        document_updated = Document.objects.filter(
            pk=document_id,
            status=Document.Status.TRASHED,
        ).update(
            status=Document.Status.ACTIVE,
            updated_at=now,
        )
        if document_updated != 1:
            raise ArchiveMutationConflict
        document = Document.objects.get(pk=document_id)
        AccessAudit.objects.create(
            document=document,
            actor_id=lawyer.user_id,
            action=AccessAudit.Action.RESTORED,
        )
    return document


def _validated_metadata(metadata):
    try:
        original_name = os.path.basename(
            (metadata["original_name"] or "").replace("\\", "/")
        )[:255]
        file_size = metadata["file_size"]
        detected_mime = metadata["detected_mime"]
    except (KeyError, AttributeError, TypeError) as error:
        raise ValueError("Validated Archive metadata is incomplete.") from error
    if (
        not original_name
        or any(ord(character) < 32 or ord(character) == 127 for character in original_name)
        or not isinstance(file_size, int)
        or isinstance(file_size, bool)
        or file_size < 0
        or file_size > 100 * 1024 * 1024
        or detected_mime
        not in {
            "application/pdf",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "image/jpeg",
            "image/png",
        }
    ):
        raise ValueError("Validated Archive metadata is outside supported limits.")
    return {
        "original_name": original_name,
        "file_size": file_size,
        "detected_mime": detected_mime,
    }


def _persist_file_version(*, document, case, lawyer, source, metadata):
    metadata = _validated_metadata(metadata)
    version_id = uuid.uuid4()
    storage_id = uuid.uuid4()
    now = timezone.now()

    with transaction.atomic():
        if document is None:
            document = Document.objects.create(
                case=case,
                original_name=metadata["original_name"],
            )
        else:
            claimed = Document.objects.filter(pk=document.pk).update(updated_at=now)
            if claimed != 1:
                raise Document.DoesNotExist
            document = Document.objects.select_related("current_version").get(
                pk=document.pk
            )
            if document.status != Document.Status.ACTIVE:
                raise Document.DoesNotExist
        last_version = (
            DocumentVersion.objects.filter(document=document)
            .order_by("-version_number")
            .values_list("version_number", flat=True)
            .first()
        )
        version_number = (last_version or 0) + 1
        data_key, wrapped_dek, key_version, key_wrap_version = new_data_key(
            document_id=document.pk,
            version_id=version_id,
        )
        version = DocumentVersion.objects.create(
            id=version_id,
            document=document,
            version_number=version_number,
            original_name=metadata["original_name"],
            storage_id=storage_id,
            file_size=metadata["file_size"],
            detected_mime=metadata["detected_mime"],
            sha256="",
            format_version=1,
            key_version=key_version,
            key_wrap_version=key_wrap_version,
            wrapped_dek=wrapped_dek,
            storage_state=DocumentVersion.StorageState.PENDING,
            uploaded_by_id=lawyer.user_id,
        )

    encrypted_metadata = write_ciphertext(
        storage_id,
        lambda output: encrypt_stream(
            source,
            output,
            document_id=document.pk,
            version_id=version.pk,
            plaintext_size=metadata["file_size"],
            data_key=data_key,
            original_name=metadata["original_name"],
            detected_mime=metadata["detected_mime"],
        ),
    )
    if (
        encrypted_metadata["file_size"] != metadata["file_size"]
        or encrypted_metadata["format_version"] != version.format_version
    ):
        raise ArchiveIntegrityError("Encrypted Archive metadata did not verify.")

    with transaction.atomic():
        changed = DocumentVersion.objects.filter(
            pk=version.pk,
            storage_state=DocumentVersion.StorageState.PENDING,
            wrapped_dek=wrapped_dek,
            key_version=key_version,
            key_wrap_version=key_wrap_version,
        ).update(
            sha256=encrypted_metadata["sha256"],
            storage_state=DocumentVersion.StorageState.READY,
        )
        if changed != 1:
            raise ArchiveMutationConflict

        claimed = Document.objects.filter(pk=document.pk).update(updated_at=now)
        if claimed != 1:
            raise Document.DoesNotExist
        current_document = Document.objects.select_related(
            "current_version"
        ).get(pk=document.pk)
        if current_document.status != Document.Status.ACTIVE:
            raise ArchiveMutationConflict
        if (
            current_document.current_version is None
            or current_document.current_version.version_number < version_number
        ):
            current_document.current_version = version
            current_document.original_name = metadata["original_name"]
            current_document.updated_at = now
            current_document.save(
                update_fields=("current_version", "original_name", "updated_at")
            )
        AccessAudit.objects.create(
            document_id=document.pk,
            actor_id=lawyer.user_id,
            action=AccessAudit.Action.UPLOADED,
            details={"version_number": version_number},
        )
    version.refresh_from_db()
    return version


def _store_validated_upload(
    *,
    identity,
    case_id,
    uploaded_file,
    validated_metadata,
    document_id=None,
):
    lawyer = _require_lawyer(identity)
    case = get_case_for_lawyer(identity=identity, case_id=case_id)
    document = None
    if document_id is not None:
        document = Document.objects.get(pk=document_id, case=case)
    return _persist_file_version(
        document=document,
        case=case,
        lawyer=lawyer,
        source=uploaded_file,
        metadata=validated_metadata,
    )


def upload_document(*, identity, case_id, uploaded_file):
    lawyer = _require_lawyer(identity)
    case = get_case_for_lawyer(identity=identity, case_id=case_id)
    metadata = validate_upload(uploaded_file)
    try:
        return _persist_file_version(
            document=None,
            case=case,
            lawyer=lawyer,
            source=uploaded_file,
            metadata=metadata,
        )
    except ArchiveKeyUnavailable as error:
        raise ArchiveEncryptionUnavailable(
            "Archive encryption keys are unavailable."
        ) from error


def upload_document_version(*, identity, document_id, uploaded_file):
    lawyer = _require_lawyer(identity)
    document = Document.objects.select_related("case").get(pk=document_id)
    get_case_for_lawyer(identity=identity, case_id=document.case_id)
    if document.status != Document.Status.ACTIVE:
        raise Document.DoesNotExist
    metadata = validate_upload(uploaded_file)
    try:
        return _persist_file_version(
            document=document,
            case=document.case,
            lawyer=lawyer,
            source=uploaded_file,
            metadata=metadata,
        )
    except ArchiveKeyUnavailable as error:
        raise ArchiveEncryptionUnavailable(
            "Archive encryption keys are unavailable."
        ) from error


def _add_document_version(
    *,
    identity,
    document_id,
    uploaded_file,
    validated_metadata,
):
    lawyer = _require_lawyer(identity)
    document = Document.objects.select_related("case").get(pk=document_id)
    get_case_for_lawyer(identity=identity, case_id=document.case_id)
    return _persist_file_version(
        document=document,
        case=document.case,
        lawyer=lawyer,
        source=uploaded_file,
        metadata=validated_metadata,
    )


def restore_document_version(*, identity, document_id, version_id):
    lawyer = _require_lawyer(identity)
    document = get_document_for_lawyer(
        identity=identity,
        document_id=document_id,
    )
    if document.status != Document.Status.ACTIVE:
        raise Document.DoesNotExist
    version = DocumentVersion.objects.filter(
        pk=version_id,
        document_id=document.pk,
        storage_state=DocumentVersion.StorageState.READY,
    ).first()
    if version is None:
        raise DocumentVersion.DoesNotExist
    if version.wrapped_dek is None or version.key_version is None:
        raise ArchiveStorageUnavailable("Archive version key metadata is unavailable.")
    if version.key_wrap_version is None:
        raise ArchiveStorageUnavailable("Archive version key metadata is unavailable.")

    verified = decrypt_to_staging(version)
    verified.close()
    expected_current_id = document.current_version_id
    with transaction.atomic():
        current = Document.objects.filter(
            pk=document.pk,
            status=Document.Status.ACTIVE,
            current_version_id=expected_current_id,
        )
        updated = current.update(
            current_version_id=version.pk,
            original_name=version.original_name,
            updated_at=timezone.now(),
        )
        if updated != 1:
            raise ArchiveMutationConflict
        AccessAudit.objects.create(
            document_id=document.pk,
            actor_id=lawyer.user_id,
            action=AccessAudit.Action.VERSION_RESTORED,
            details={"version_number": version.version_number},
        )
    return Document.objects.get(pk=document.pk)


@dataclass
class ArchiveDownload:
    plaintext: VerifiedPlaintext
    filename: str
    content_type: str

    def close(self):
        self.plaintext.close()


def _download_current_version(*, document, actor_id):
    allowed_mime_types = {
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "image/jpeg",
        "image/png",
    }
    if (
        document.status != Document.Status.ACTIVE
        or document.current_version_id is None
        or document.current_version.document_id != document.pk
        or document.current_version.storage_state
        != DocumentVersion.StorageState.READY
        or document.current_version.wrapped_dek is None
        or document.current_version.key_version is None
        or document.current_version.key_wrap_version is None
        or document.current_version.detected_mime not in allowed_mime_types
    ):
        raise ArchiveStorageUnavailable("Archive content is unavailable.")
    verified = decrypt_to_staging(document.current_version)
    try:
        AccessAudit.objects.create(
            document=document,
            actor_id=actor_id,
            action=AccessAudit.Action.DOWNLOAD,
            details={
                "version_number": document.current_version.version_number,
            },
        )
    except Exception:
        verified.close()
        raise
    return ArchiveDownload(
        plaintext=verified,
        filename=os.path.basename(
            document.current_version.original_name.replace("\\", "/")
        ).replace("\r", "").replace("\n", "") or "document",
        content_type=document.current_version.detected_mime,
    )


def reconcile_pending_version(version):
    if version.storage_state != DocumentVersion.StorageState.PENDING:
        raise ValueError("Only pending Archive versions can be reconciled.")
    if (
        version.wrapped_dek is None
        or version.key_version is None
        or version.key_wrap_version is None
    ):
        raise ArchiveStorageUnavailable("Pending Archive key metadata is unavailable.")
    if not ciphertext_exists(version.storage_id):
        return False

    verified = decrypt_to_staging(version, recover_pending=True)
    sha256 = verified.metadata["sha256"]
    verified.close()
    now = timezone.now()
    with transaction.atomic():
        changed = DocumentVersion.objects.filter(
            pk=version.pk,
            storage_state=DocumentVersion.StorageState.PENDING,
            wrapped_dek=version.wrapped_dek,
            key_version=version.key_version,
            key_wrap_version=version.key_wrap_version,
        ).update(
            sha256=sha256,
            storage_state=DocumentVersion.StorageState.READY,
        )
        if changed != 1:
            raise ArchiveMutationConflict
        claimed = Document.objects.filter(pk=version.document_id).update(
            updated_at=now
        )
        if claimed != 1:
            raise Document.DoesNotExist
        document = Document.objects.select_related("current_version").get(
            pk=version.document_id
        )
        if document.status == Document.Status.ACTIVE and (
            document.current_version is None
            or document.current_version.version_number < version.version_number
        ):
            document.current_version_id = version.pk
            document.original_name = version.original_name
            document.updated_at = now
            document.save(
                update_fields=("current_version", "original_name", "updated_at")
            )
        AccessAudit.objects.create(
            document_id=version.document_id,
            actor_id=version.uploaded_by_id,
            action=AccessAudit.Action.UPLOADED,
            details={"version_number": version.version_number},
        )
    return True


def download_document(*, identity, document_id):
    document = get_document_for_lawyer(
        identity=identity,
        document_id=document_id,
    )
    lawyer = _require_lawyer(identity)
    return _download_current_version(
        document=document,
        actor_id=lawyer.user_id,
    )


def download_client_document(*, identity, document_id):
    client = _require_client(identity)
    document = get_document_for_client(
        identity=identity,
        document_id=document_id,
    )
    return _download_current_version(
        document=document,
        actor_id=client.user_id,
    )
