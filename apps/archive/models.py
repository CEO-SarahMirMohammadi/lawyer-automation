import uuid

from django.db import models

from apps.cases.models import Case


class Document(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "فعال"
        TRASHED = "trashed", "سطل زباله"

    class Visibility(models.TextChoices):
        LAWYER_PRIVATE = "lawyer_private", "خصوصی وکیل"
        CLIENT_VISIBLE = "client_visible", "قابل مشاهده برای موکل"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(
        Case,
        on_delete=models.PROTECT,
        related_name="documents",
    )
    current_version = models.ForeignKey(
        "DocumentVersion",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    original_name = models.CharField(max_length=255)
    visibility = models.CharField(
        max_length=20,
        choices=Visibility.choices,
        default=Visibility.LAWYER_PRIVATE,
    )
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "archive_documents"
        ordering = ("-updated_at", "-created_at")
        indexes = [
            models.Index(
                fields=("case", "status"),
                name="archive_case_status_idx",
            ),
        ]


class DocumentVersion(models.Model):
    class StorageState(models.TextChoices):
        METADATA_ONLY = "metadata_only", "فقط فراداده"
        PENDING = "pending", "در انتظار ذخیره"
        READY = "ready", "آماده"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(
        Document,
        on_delete=models.PROTECT,
        related_name="versions",
    )
    version_number = models.PositiveIntegerField()
    original_name = models.CharField(max_length=255)
    storage_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    file_size = models.PositiveBigIntegerField()
    detected_mime = models.CharField(max_length=100)
    sha256 = models.CharField(max_length=64)
    format_version = models.PositiveSmallIntegerField(null=True, blank=True)
    key_version = models.PositiveSmallIntegerField(null=True, blank=True)
    key_wrap_version = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
    )
    wrapped_dek = models.BinaryField(null=True, blank=True, editable=False)
    storage_state = models.CharField(
        max_length=16,
        choices=StorageState.choices,
        default=StorageState.METADATA_ONLY,
    )
    uploaded_by_id = models.UUIDField()
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "archive_document_versions"
        ordering = ("document_id", "version_number")
        constraints = [
            models.UniqueConstraint(
                fields=("document", "version_number"),
                name="archive_document_version_uniq",
            ),
        ]


class TrashEntry(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(
        Document,
        on_delete=models.PROTECT,
        related_name="trash_entries",
    )
    trashed_by_id = models.UUIDField()
    trashed_at = models.DateTimeField(auto_now_add=True)
    restored_by_id = models.UUIDField(null=True, blank=True)
    restored_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "archive_trash_entries"
        ordering = ("-trashed_at",)
        indexes = [
            models.Index(
                fields=("document", "restored_at"),
                name="archive_trash_doc_restore_idx",
            ),
        ]


class AccessAudit(models.Model):
    class Action(models.TextChoices):
        VIEW = "view", "مشاهده"
        DOWNLOAD = "download", "دریافت"
        UPLOADED = "uploaded", "بارگذاری"
        VISIBILITY_CHANGED = "visibility_changed", "تغییر سطح دسترسی"
        TRASHED = "trashed", "انتقال به سطل زباله"
        RESTORED = "restored", "بازیابی"
        VERSION_RESTORED = "version_restored", "بازیابی نسخه"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(
        Document,
        on_delete=models.PROTECT,
        related_name="access_audits",
    )
    actor_id = models.UUIDField()
    action = models.CharField(max_length=24, choices=Action.choices)
    details = models.JSONField(default=dict)
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "archive_access_audit"
        ordering = ("occurred_at",)
