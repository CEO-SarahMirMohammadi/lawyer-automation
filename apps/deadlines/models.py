import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.cases.models import Case


class Deadline(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "در انتظار"
        COMPLETED = "completed", "انجام‌شده"
        CANCELLED = "cancelled", "لغوشده"

    class Priority(models.TextChoices):
        LOW = "low", "کم"
        NORMAL = "normal", "معمولی"
        HIGH = "high", "زیاد"
        URGENT = "urgent", "فوری"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(
        Case,
        on_delete=models.PROTECT,
        related_name="deadlines",
    )
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, max_length=4_000)
    due_at = models.DateTimeField()
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.PENDING,
    )
    priority = models.CharField(
        max_length=12,
        choices=Priority.choices,
        default=Priority.NORMAL,
    )
    created_by_id = models.UUIDField()
    updated_by_id = models.UUIDField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "dl_deadlines"
        ordering = ("due_at", "created_at")
        indexes = [
            models.Index(
                fields=("status", "due_at"),
                name="dl_status_due_idx",
            ),
            models.Index(
                fields=("case", "deleted_at"),
                name="dl_case_deleted_idx",
            ),
        ]

    def clean(self):
        super().clean()
        if self.due_at and settings.USE_TZ and timezone.is_naive(self.due_at):
            raise ValidationError(
                {"due_at": "زمان سررسید باید دارای منطقهٔ زمانی باشد."}
            )


class DeadlineAuditEvent(models.Model):
    class Action(models.TextChoices):
        CREATED = "created", "ایجاد"
        UPDATED = "updated", "ویرایش"
        STATUS_CHANGED = "status_changed", "تغییر وضعیت"
        SOFT_DELETED = "soft_deleted", "حذف منطقی"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    deadline = models.ForeignKey(
        Deadline,
        on_delete=models.PROTECT,
        related_name="audit_events",
    )
    actor_id = models.UUIDField()
    action = models.CharField(max_length=20, choices=Action.choices)
    changed_fields = models.JSONField(default=list)
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "dl_deadline_audit"
        ordering = ("-occurred_at",)
        indexes = [
            models.Index(
                fields=("deadline", "-occurred_at"),
                name="dl_audit_deadline_idx",
            )
        ]
