from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from apps.accounts.selectors import get_authenticated_lawyer_identity
from apps.cases.forms import (
    CaseCloseForm,
    CaseCreateForm,
    CaseEventForm,
    CaseListValueForm,
    CaseNoteForm,
    CaseUpdateForm,
)
from apps.cases.models import Case
from apps.cases.services import (
    InvalidCaseListValue,
    add_case_event,
    add_case_note,
    archive_case,
    close_case,
    create_case,
    create_case_list_value,
    deactivate_case_list_value,
    get_case_for_client,
    get_case_for_lawyer,
    list_active_case_list_values,
    list_cases_for_client,
    list_cases_for_lawyer,
    update_case,
)
from apps.clients.services import (
    list_case_client_profiles,
    resolve_case_client_profile,
)


def _lawyer_identity(request):
    identity = get_authenticated_lawyer_identity(request.user)
    if identity is None:
        raise PermissionDenied
    return identity


def _client_identity(request):
    from apps.accounts.selectors import get_authenticated_client_identity

    identity = get_authenticated_client_identity(request.user)
    if identity is None:
        raise PermissionDenied
    return identity


def _case_detail_url(case):
    return reverse("cases_panel:case_detail", kwargs={"case_id": case.pk})


@login_required
@never_cache
@require_http_methods(["GET"])
def lawyer_case_list(request):
    identity = _lawyer_identity(request)
    return render(
        request,
        "cases/panel_list.html",
        {"cases": list_cases_for_lawyer(identity=identity)},
    )


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def lawyer_case_create(request):
    identity = _lawyer_identity(request)
    profiles = list_case_client_profiles(identity=identity)
    if request.method == "POST":
        form = CaseCreateForm(request.POST, client_profiles=profiles)
        if form.is_valid():
            profile_reference = resolve_case_client_profile(
                form.cleaned_data["client_profile_id"],
                identity=identity,
            )
            case = create_case(
                identity=identity,
                client_profile_reference=profile_reference,
                title=form.cleaned_data["title"],
                case_type_id=form.cleaned_data["case_type_id"].pk,
                stage_id=form.cleaned_data["stage_id"].pk,
                opened_on=form.cleaned_data["opened_on"],
                court_branch=form.cleaned_data["court_branch"],
                case_number=form.cleaned_data["case_number"],
                short_note=form.cleaned_data["short_note"],
            )
            messages.success(request, "پرونده ایجاد شد.")
            return redirect(_case_detail_url(case))
    else:
        form = CaseCreateForm(client_profiles=profiles)
    return render(request, "cases/panel_form.html", {"form": form})


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def lawyer_case_detail(request, case_id):
    identity = _lawyer_identity(request)
    try:
        case = get_case_for_lawyer(identity=identity, case_id=case_id)
    except Case.DoesNotExist as error:
        raise Http404 from error

    forms = {
        "update": CaseUpdateForm(case=case),
        "note": CaseNoteForm(),
        "event": CaseEventForm(),
        "close": CaseCloseForm(),
    }
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "update":
            form = CaseUpdateForm(request.POST, case=case)
            if form.is_valid():
                values = {
                    key: (
                        value.pk
                        if key.endswith("_id") and value is not None
                        else value
                    )
                    for key, value in form.cleaned_data.items()
                }
                case = update_case(identity=identity, case_id=case.pk, values=values)
                messages.success(request, "اطلاعات پرونده ذخیره شد.")
                return redirect(_case_detail_url(case))
            forms["update"] = form
        elif action == "note":
            form = CaseNoteForm(request.POST)
            if form.is_valid():
                add_case_note(
                    identity=identity,
                    case_id=case.pk,
                    body=form.cleaned_data["body"],
                )
                messages.success(request, "یادداشت داخلی ثبت شد.")
                return redirect(_case_detail_url(case))
            forms["note"] = form
        elif action == "event":
            form = CaseEventForm(request.POST)
            if form.is_valid():
                add_case_event(
                    identity=identity,
                    case_id=case.pk,
                    **form.cleaned_data,
                )
                messages.success(request, "رویداد پرونده ثبت شد.")
                return redirect(_case_detail_url(case))
            forms["event"] = form
        elif action == "close":
            form = CaseCloseForm(request.POST)
            if form.is_valid():
                case = close_case(
                    identity=identity,
                    case_id=case.pk,
                    closed_on=form.cleaned_data["closed_on"],
                    outcome_id=form.cleaned_data["outcome_id"].pk,
                )
                messages.success(request, "پرونده مختومه شد.")
                return redirect(_case_detail_url(case))
            forms["close"] = form
        elif action == "archive":
            case = archive_case(identity=identity, case_id=case.pk)
            messages.success(request, "پرونده بایگانی شد.")
            return redirect(_case_detail_url(case))
        else:
            raise PermissionDenied

    return render(
        request,
        "cases/panel_detail.html",
        {
            "case": case,
            "forms": forms,
            "notes": case.notes.all(),
            "events": case.events.all(),
        },
    )


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def lawyer_case_lists(request):
    identity = _lawyer_identity(request)
    if request.method == "POST":
        form = CaseListValueForm(request.POST)
        if form.is_valid():
            try:
                create_case_list_value(
                    identity=identity,
                    kind=form.cleaned_data["kind"],
                    label=form.cleaned_data["label"],
                )
            except InvalidCaseListValue:
                form.add_error("label", "مقدار فهرست معتبر نیست.")
            else:
                messages.success(request, "مقدار فهرست اضافه شد.")
                return redirect("cases_panel:case_lists")
    else:
        form = CaseListValueForm()
    return render(
        request,
        "cases/panel_lists.html",
        {
            "form": form,
            "values": list_active_case_list_values(identity=identity),
        },
    )


@login_required
@never_cache
@require_POST
def lawyer_case_list_deactivate(request, value_id):
    identity = _lawyer_identity(request)
    deactivate_case_list_value(identity=identity, value_id=value_id)
    messages.success(request, "مقدار فهرست غیرفعال شد.")
    return redirect("cases_panel:case_lists")


@login_required
@never_cache
@require_http_methods(["GET"])
def client_case_list(request):
    identity = _client_identity(request)
    return render(
        request,
        "cases/client_list.html",
        {"cases": list_cases_for_client(identity=identity)},
    )


@login_required
@never_cache
@require_http_methods(["GET"])
def client_case_detail(request, case_id):
    identity = _client_identity(request)
    try:
        case = get_case_for_client(identity=identity, case_id=case_id)
    except Case.DoesNotExist as error:
        raise Http404 from error
    return render(request, "cases/client_detail.html", {"case": case})
