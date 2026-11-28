import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class CaseListValue(models.Model):
    class Kind(models.TextChoices):
        TYPE = "type", "نوع پرونده"
        STAGE = "stage", "مرحله"
        OUTCOME = "outcome", "نتیجه"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    label = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "cases_list_values"
        ordering = ("kind", "label")
        constraints = [
            models.UniqueConstraint(
                fields=("kind", "label"),
                name="cases_list_kind_label_uniq",
            )
        ]

    def __str__(self):
        return self.label


class Case(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "فعال"
        CLOSED = "closed", "مختومه"
        ARCHIVED = "archived", "بایگانی‌شده"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client_profile = models.ForeignKey(
        "clients.ClientProfile",
        on_delete=models.PROTECT,
        related_name="cases",
    )
    title = models.CharField(max_length=200)
    case_type = models.ForeignKey(
        CaseListValue,
        on_delete=models.PROTECT,
        related_name="typed_cases",
        limit_choices_to={"kind": CaseListValue.Kind.TYPE},
    )
    stage = models.ForeignKey(
        CaseListValue,
        on_delete=models.PROTECT,
        related_name="staged_cases",
        limit_choices_to={"kind": CaseListValue.Kind.STAGE},
    )
    court_branch = models.CharField(max_length=200, blank=True)
    case_number = models.CharField(max_length=100, blank=True)
    opened_on = models.DateField()
    closed_on = models.DateField(null=True, blank=True)
    outcome = models.ForeignKey(
        CaseListValue,
        on_delete=models.PROTECT,
        related_name="outcome_cases",
        null=True,
        blank=True,
        limit_choices_to={"kind": CaseListValue.Kind.OUTCOME},
    )
    short_note = models.TextField(blank=True)
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "cases_cases"
        ordering = ("-updated_at", "-created_at")
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(status="closed", closed_on__isnull=False, outcome__isnull=False)
                    | ~Q(status="closed")
                ),
                name="cases_closed_requires_date_outcome",
            )
        ]

    def __str__(self):
        return self.title

    def clean(self):
        super().clean()
        errors = {}
        if self.opened_on and self.closed_on and self.closed_on < self.opened_on:
            errors["closed_on"] = "تاریخ پایان نمی‌تواند پیش از تاریخ شروع باشد."
        if self.status == self.Status.CLOSED and not self.outcome_id:
            errors["outcome"] = "برای بستن پرونده، انتخاب نتیجه الزامی است."
        for field_name, expected_kind in (
            ("case_type", CaseListValue.Kind.TYPE),
            ("stage", CaseListValue.Kind.STAGE),
            ("outcome", CaseListValue.Kind.OUTCOME),
        ):
            value = getattr(self, f"{field_name}_id")
            if value:
                actual_kind = CaseListValue.objects.filter(
                    pk=value,
                ).values_list("kind", flat=True).first()
                if actual_kind is not None and actual_kind != expected_kind:
                    errors[field_name] = "مقدار انتخاب‌شده از نوع درستی نیست."
        if errors:
            raise ValidationError(errors)


class CaseNote(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(
        Case,
        on_delete=models.PROTECT,
        related_name="notes",
    )
    body = models.TextField()
    created_by_id = models.UUIDField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "cases_notes"
        ordering = ("-created_at",)


class CaseEvent(models.Model):
    class Kind(models.TextChoices):
        HEARING = "hearing", "جلسه"
        RULING_NOTIFIED = "ruling_notified", "ابلاغ رأی"
        FILED = "filed", "ثبت لایحه"
        OTHER = "other", "سایر"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(
        Case,
        on_delete=models.PROTECT,
        related_name="events",
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    event_date = models.DateField()
    event_time = models.TimeField(null=True, blank=True)
    title = models.CharField(max_length=200)
    note = models.TextField(blank=True)
    created_by_id = models.UUIDField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "cases_events"
        ordering = ("event_date", "event_time", "created_at")


class CaseStatusHistory(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(
        Case,
        on_delete=models.PROTECT,
        related_name="status_history",
    )
    previous_status = models.CharField(max_length=12, blank=True)
    new_status = models.CharField(max_length=12, choices=Case.Status.choices)
    actor_id = models.UUIDField()
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "cases_status_history"
        ordering = ("occurred_at",)


class CaseAuditEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(
        Case,
        on_delete=models.PROTECT,
        related_name="audit_events",
    )
    actor_id = models.UUIDField()
    action = models.CharField(max_length=32)
    changed_fields = models.JSONField(default=list)
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "cases_audit_events"
        ordering = ("occurred_at",)
