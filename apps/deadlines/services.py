import math
from datetime import datetime, time, timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count
from django.db.models.functions import TruncDate
from django.utils import timezone

from apps.accounts.selectors import validate_active_lawyer_identity
from apps.cases.models import Case
from apps.cases.selectors import list_lawyer_cases
from apps.cases.services import get_case_for_lawyer
from apps.deadlines.models import Deadline, DeadlineAuditEvent


def _require_lawyer(identity):
    lawyer = validate_active_lawyer_identity(identity)
    if lawyer is None:
        raise PermissionDenied
    return lawyer


def _deadline_queryset():
    return Deadline.objects.filter(deleted_at__isnull=True).select_related(
        "case",
        "case__case_type",
        "case__client_profile",
    )


def list_deadlines_for_lawyer(*, identity, status=None, case_id=None):
    _require_lawyer(identity)
    deadlines = _deadline_queryset()
    if status:
        if status not in Deadline.Status.values:
            raise ValidationError("وضعیت مهلت معتبر نیست.")
        deadlines = deadlines.filter(status=status)
    if case_id is not None:
        get_case_for_lawyer(identity=identity, case_id=case_id)
        deadlines = deadlines.filter(case_id=case_id)
    return deadlines


def get_deadline_for_lawyer(*, identity, deadline_id):
    _require_lawyer(identity)
    return _deadline_queryset().get(pk=deadline_id)


def create_deadline(
    *,
    identity,
    case_id,
    title,
    description,
    due_at,
    priority=Deadline.Priority.NORMAL,
    status=Deadline.Status.PENDING,
):
    lawyer = _require_lawyer(identity)
    case = get_case_for_lawyer(identity=identity, case_id=case_id)
    deadline = Deadline(
        case=case,
        title=title,
        description=description,
        due_at=due_at,
        priority=priority,
        status=status,
        created_by_id=lawyer.user_id,
        updated_by_id=lawyer.user_id,
    )
    deadline.full_clean()
    with transaction.atomic():
        get_case_for_lawyer(identity=identity, case_id=case_id)
        deadline.save()
        DeadlineAuditEvent.objects.create(
            deadline=deadline,
            actor_id=lawyer.user_id,
            action=DeadlineAuditEvent.Action.CREATED,
            changed_fields=[
                "case",
                "title",
                "description",
                "due_at",
                "priority",
                "status",
            ],
        )
    return deadline


def update_deadline(
    *,
    identity,
    deadline_id,
    case_id,
    title,
    description,
    due_at,
    priority,
    status,
):
    lawyer = _require_lawyer(identity)
    get_case_for_lawyer(identity=identity, case_id=case_id)
    with transaction.atomic():
        deadline = _deadline_queryset().select_for_update().get(pk=deadline_id)
        changed_fields = []
        values = {
            "case_id": case_id,
            "title": title,
            "description": description,
            "due_at": due_at,
            "priority": priority,
            "status": status,
        }
        for field_name, value in values.items():
            if getattr(deadline, field_name) != value:
                setattr(deadline, field_name, value)
                changed_fields.append(field_name.removesuffix("_id"))
        if not changed_fields:
            return deadline
        deadline.updated_by_id = lawyer.user_id
        changed_fields.append("updated_by")
        deadline.full_clean()
        get_case_for_lawyer(identity=identity, case_id=case_id)
        deadline.save()
        DeadlineAuditEvent.objects.create(
            deadline=deadline,
            actor_id=lawyer.user_id,
            action=(
                DeadlineAuditEvent.Action.STATUS_CHANGED
                if "status" in changed_fields
                else DeadlineAuditEvent.Action.UPDATED
            ),
            changed_fields=sorted(changed_fields),
        )
    return deadline


def change_deadline_status(*, identity, deadline_id, status):
    lawyer = _require_lawyer(identity)
    if status not in Deadline.Status.values:
        raise ValidationError("وضعیت مهلت معتبر نیست.")
    with transaction.atomic():
        deadline = _deadline_queryset().select_for_update().get(pk=deadline_id)
        if deadline.status == status:
            return deadline
        deadline.status = status
        deadline.updated_by_id = lawyer.user_id
        deadline.full_clean()
        deadline.save(update_fields=("status", "updated_by_id", "updated_at"))
        DeadlineAuditEvent.objects.create(
            deadline=deadline,
            actor_id=lawyer.user_id,
            action=DeadlineAuditEvent.Action.STATUS_CHANGED,
            changed_fields=["status", "updated_by"],
        )
    return deadline


def soft_delete_deadline(*, identity, deadline_id):
    lawyer = _require_lawyer(identity)
    with transaction.atomic():
        deadline = _deadline_queryset().select_for_update().get(pk=deadline_id)
        deadline.deleted_at = timezone.now()
        deadline.updated_by_id = lawyer.user_id
        deadline.save(update_fields=("deleted_at", "updated_by_id", "updated_at"))
        DeadlineAuditEvent.objects.create(
            deadline=deadline,
            actor_id=lawyer.user_id,
            action=DeadlineAuditEvent.Action.SOFT_DELETED,
            changed_fields=["deleted_at", "updated_by"],
        )
    return deadline


def _local_day_start(day):
    naive_start = datetime.combine(day, time.min)
    return timezone.make_aware(naive_start, timezone.get_current_timezone())


def get_lawyer_dashboard(*, identity, now=None):
    _require_lawyer(identity)
    now = now or timezone.now()
    local_today = timezone.localtime(now).date()
    tomorrow_start = _local_day_start(local_today + timedelta(days=1))
    next_week_end = _local_day_start(local_today + timedelta(days=8))
    pending = _deadline_queryset().filter(status=Deadline.Status.PENDING)
    overdue = pending.filter(due_at__lt=now).order_by("due_at")
    today = pending.filter(
        due_at__gte=now,
        due_at__lt=tomorrow_start,
    ).order_by("due_at")
    upcoming = pending.filter(
        due_at__gte=tomorrow_start,
        due_at__lt=next_week_end,
    ).order_by("due_at")
    daily_counts = dict(
        pending.filter(due_at__gte=now, due_at__lt=next_week_end)
        .annotate(
            local_due_date=TruncDate(
                "due_at",
                tzinfo=timezone.get_current_timezone(),
            )
        )
        .order_by()
        .values("local_due_date")
        .annotate(count=Count("pk"))
        .values_list("local_due_date", "count")
    )
    weekly_deadline_chart = [
        {
            "date": local_today + timedelta(days=offset),
            "count": daily_counts.get(
                local_today + timedelta(days=offset),
                0,
            ),
            "is_today": offset == 0,
        }
        for offset in range(8)
    ]
    weekly_deadline_chart_total = sum(
        point["count"] for point in weekly_deadline_chart
    )
    weekly_deadline_chart_max = max(
        (point["count"] for point in weekly_deadline_chart),
        default=0,
    ) or 1

    status_counts = dict(
        _deadline_queryset()
        .order_by()
        .values("status")
        .annotate(count=Count("pk"))
        .values_list("status", "count")
    )
    deadline_status_total = sum(
        status_counts.get(status, 0)
        for status, _label in Deadline.Status.choices
    )
    circumference = 2 * math.pi * 40
    offset = 0
    deadline_status_chart = []
    for status, label in Deadline.Status.choices:
        count = status_counts.get(status, 0)
        segment_length = (
            circumference * count / deadline_status_total
            if deadline_status_total
            else 0
        )
        deadline_status_chart.append(
            {
                "status": status,
                "label": label,
                "count": count,
                "percentage": (
                    round(100 * count / deadline_status_total)
                    if deadline_status_total
                    else 0
                ),
                "dasharray": (
                    f"{segment_length:.3f} "
                    f"{circumference - segment_length:.3f}"
                ),
                "dashoffset": f"{-offset:.3f}",
            }
        )
        offset += segment_length

    cases = list_lawyer_cases()
    return {
        "active_case_count": cases.filter(status=Case.Status.ACTIVE).count(),
        "archived_case_count": cases.filter(status=Case.Status.ARCHIVED).count(),
        "today_deadlines": today[:20],
        "today_deadline_count": today.count(),
        "upcoming_deadlines": upcoming[:20],
        "upcoming_deadline_count": upcoming.count(),
        "overdue_deadlines": overdue[:20],
        "overdue_deadline_count": overdue.count(),
        "completed_deadline_count": status_counts.get(
            Deadline.Status.COMPLETED,
            0,
        ),
        "weekly_deadline_chart": weekly_deadline_chart,
        "weekly_deadline_chart_total": weekly_deadline_chart_total,
        "weekly_deadline_chart_max": weekly_deadline_chart_max,
        "deadline_status_chart": deadline_status_chart,
        "deadline_status_total": deadline_status_total,
        "recent_cases": cases.order_by("-updated_at", "-created_at")[:5],
        "local_today": local_today,
        "now": now,
    }
