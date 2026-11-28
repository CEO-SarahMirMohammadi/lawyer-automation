from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction

from apps.accounts.selectors import (
    validate_active_client_identity,
    validate_active_lawyer_identity,
)
from apps.cases.models import (
    Case,
    CaseAuditEvent,
    CaseEvent,
    CaseListValue,
    CaseNote,
    CaseStatusHistory,
)
from apps.cases.selectors import (
    get_client_case,
    get_lawyer_case,
    list_client_cases,
    list_lawyer_cases,
)
from apps.clients.services import (
    get_own_profile,
    validate_case_client_profile_reference,
)


class InvalidCaseListValue(Exception):
    pass


def _validate_active_list_value(value_id, expected_kind):
    if not CaseListValue.objects.filter(
        pk=value_id,
        kind=expected_kind,
        is_active=True,
    ).exists():
        raise ValidationError("مقدار فهرست انتخاب‌شده معتبر یا فعال نیست.")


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


def create_case(
    *,
    identity,
    client_profile_reference,
    title,
    case_type_id,
    stage_id,
    opened_on,
    court_branch="",
    case_number="",
    short_note="",
):
    lawyer = _require_lawyer(identity)
    _validate_active_list_value(case_type_id, CaseListValue.Kind.TYPE)
    _validate_active_list_value(stage_id, CaseListValue.Kind.STAGE)
    validate_case_client_profile_reference(
        client_profile_reference,
        identity=lawyer,
    )
    case = Case(
        client_profile_id=client_profile_reference.profile_id,
        title=title,
        case_type_id=case_type_id,
        stage_id=stage_id,
        opened_on=opened_on,
        court_branch=court_branch,
        case_number=case_number,
        short_note=short_note,
    )
    case.full_clean()
    with transaction.atomic():
        validate_case_client_profile_reference(
            client_profile_reference,
            identity=lawyer,
        )
        case.save()
        CaseStatusHistory.objects.create(
            case=case,
            previous_status="",
            new_status=case.status,
            actor_id=lawyer.user_id,
        )
        CaseAuditEvent.objects.create(
            case=case,
            actor_id=lawyer.user_id,
            action="created",
            changed_fields=[
                "client_profile",
                "title",
                "case_type",
                "stage",
                "opened_on",
                "court_branch",
                "case_number",
                "short_note",
            ],
        )
    return case


def _update_case(*, identity, case_id, values, allow_status_change=False):
    lawyer = _require_lawyer(identity)
    allowed_fields = {
        "title",
        "case_type_id",
        "stage_id",
        "court_branch",
        "case_number",
        "opened_on",
        "closed_on",
        "outcome_id",
        "short_note",
    }
    if allow_status_change:
        allowed_fields.add("status")
    if set(values) - allowed_fields:
        raise ValidationError("فیلدهای غیرمجاز برای ویرایش پرونده ارسال شده‌اند.")
    with transaction.atomic():
        case = get_lawyer_case(case_id)
        case = Case.objects.select_for_update().get(pk=case.pk)
        if (
            "case_type_id" in values
            and values["case_type_id"] != case.case_type_id
        ):
            _validate_active_list_value(
                values["case_type_id"],
                CaseListValue.Kind.TYPE,
            )
        if "stage_id" in values and values["stage_id"] != case.stage_id:
            _validate_active_list_value(
                values["stage_id"],
                CaseListValue.Kind.STAGE,
            )
        if (
            "outcome_id" in values
            and values["outcome_id"] != case.outcome_id
            and values["outcome_id"] is not None
        ):
            _validate_active_list_value(
                values["outcome_id"],
                CaseListValue.Kind.OUTCOME,
            )
        previous_status = case.status
        changed_fields = []
        for field_name, value in values.items():
            if getattr(case, field_name) != value:
                setattr(case, field_name, value)
                changed_fields.append(field_name.removesuffix("_id"))
        case.full_clean()
        if changed_fields:
            case.save()
            if case.status != previous_status:
                CaseStatusHistory.objects.create(
                    case=case,
                    previous_status=previous_status,
                    new_status=case.status,
                    actor_id=lawyer.user_id,
                )
            CaseAuditEvent.objects.create(
                case=case,
                actor_id=lawyer.user_id,
                action="updated",
                changed_fields=sorted(set(changed_fields)),
            )
    return case


def update_case(*, identity, case_id, values):
    return _update_case(
        identity=identity,
        case_id=case_id,
        values=values,
    )


def archive_case(*, identity, case_id):
    lawyer = _require_lawyer(identity)
    with transaction.atomic():
        case = Case.objects.select_for_update().get(pk=case_id)
        if case.status == Case.Status.ARCHIVED:
            return case
        previous_status = case.status
        case.status = Case.Status.ARCHIVED
        case.full_clean()
        case.save(update_fields=("status", "updated_at"))
        CaseStatusHistory.objects.create(
            case=case,
            previous_status=previous_status,
            new_status=case.status,
            actor_id=lawyer.user_id,
        )
        CaseAuditEvent.objects.create(
            case=case,
            actor_id=lawyer.user_id,
            action="archived",
            changed_fields=["status"],
        )
    return case


def close_case(*, identity, case_id, closed_on, outcome_id):
    return _update_case(
        identity=identity,
        case_id=case_id,
        values={
            "closed_on": closed_on,
            "outcome_id": outcome_id,
            "status": Case.Status.CLOSED,
        },
        allow_status_change=True,
    )


def add_case_note(*, identity, case_id, body):
    lawyer = _require_lawyer(identity)
    with transaction.atomic():
        case = get_lawyer_case(case_id)
        note = CaseNote.objects.create(
            case=case,
            body=body,
            created_by_id=lawyer.user_id,
        )
        CaseAuditEvent.objects.create(
            case=case,
            actor_id=lawyer.user_id,
            action="note_added",
            changed_fields=[],
        )
    return note


def add_case_event(*, identity, case_id, kind, event_date, event_time, title, note):
    lawyer = _require_lawyer(identity)
    with transaction.atomic():
        case = get_lawyer_case(case_id)
        event = CaseEvent.objects.create(
            case=case,
            kind=kind,
            event_date=event_date,
            event_time=event_time,
            title=title,
            note=note,
            created_by_id=lawyer.user_id,
        )
        CaseAuditEvent.objects.create(
            case=case,
            actor_id=lawyer.user_id,
            action="event_added",
            changed_fields=[],
        )
    return event


def list_cases_for_lawyer(*, identity, include_archived=True):
    _require_lawyer(identity)
    cases = list_lawyer_cases()
    if not include_archived:
        cases = cases.exclude(status=Case.Status.ARCHIVED)
    return cases


def get_case_for_lawyer(*, identity, case_id):
    _require_lawyer(identity)
    return get_lawyer_case(case_id)


def list_cases_for_client(*, identity):
    client = _require_client(identity)
    profile = get_own_profile(client)
    return list_client_cases(profile.pk)


def get_case_for_client(*, identity, case_id):
    client = _require_client(identity)
    profile = get_own_profile(client)
    return get_client_case(case_id, profile.pk)


def create_case_list_value(*, identity, kind, label):
    _require_lawyer(identity)
    if (
        not isinstance(kind, str)
        or not isinstance(label, str)
        or kind not in CaseListValue.Kind.values
        or not label.strip()
    ):
        raise InvalidCaseListValue
    value = CaseListValue(kind=kind, label=label.strip())
    try:
        value.full_clean()
        value.save()
    except (IntegrityError, ValidationError) as error:
        raise InvalidCaseListValue from error
    return value


def deactivate_case_list_value(*, identity, value_id):
    _require_lawyer(identity)
    with transaction.atomic():
        value = CaseListValue.objects.select_for_update().get(pk=value_id)
        value.is_active = False
        value.save(update_fields=("is_active",))
    return value


def list_active_case_list_values(*, identity):
    _require_lawyer(identity)
    return CaseListValue.objects.filter(is_active=True)
