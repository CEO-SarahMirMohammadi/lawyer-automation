from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.selectors import get_authenticated_lawyer_identity
from apps.cases.models import Case
from apps.deadlines.forms import (
    DeadlineFilterForm,
    DeadlineForm,
    DeadlineStatusForm,
)
from apps.deadlines.models import Deadline
from apps.deadlines.services import (
    change_deadline_status,
    create_deadline,
    get_deadline_for_lawyer,
    get_lawyer_dashboard,
    list_deadlines_for_lawyer,
    soft_delete_deadline,
    update_deadline,
)


def _lawyer_identity(request):
    identity = get_authenticated_lawyer_identity(request.user)
    if identity is None:
        raise PermissionDenied
    return identity


def _get_deadline(identity, deadline_id):
    try:
        return get_deadline_for_lawyer(
            identity=identity,
            deadline_id=deadline_id,
        )
    except Deadline.DoesNotExist as error:
        raise Http404 from error


@login_required
@never_cache
@require_GET
def dashboard(request):
    identity = _lawyer_identity(request)
    context = get_lawyer_dashboard(identity=identity)
    return render(request, "deadlines/dashboard.html", context)


@login_required
@never_cache
@require_GET
def deadline_list(request):
    identity = _lawyer_identity(request)
    filter_form = DeadlineFilterForm(request.GET)
    if filter_form.is_valid():
        deadlines = list_deadlines_for_lawyer(
            identity=identity,
            status=filter_form.cleaned_data["status"],
            case_id=filter_form.cleaned_data["case_id"],
        )
    else:
        deadlines = Deadline.objects.none()
    return render(
        request,
        "deadlines/list.html",
        {"deadlines": deadlines, "filter_form": filter_form},
    )


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def deadline_create(request):
    identity = _lawyer_identity(request)
    form = DeadlineForm(
        request.POST or None,
        identity=identity,
        initial=(
            {"case": request.GET.get("case_id") or request.GET.get("case")}
            if request.method == "GET"
            else None
        ),
    )
    if request.method == "POST" and form.is_valid():
        try:
            deadline = create_deadline(
                identity=identity,
                case_id=form.cleaned_data["case"].pk,
                title=form.cleaned_data["title"],
                description=form.cleaned_data["description"],
                due_at=form.cleaned_data["due_at"],
                priority=form.cleaned_data["priority"],
            )
        except Case.DoesNotExist:
            form.add_error("case", "پروندهٔ انتخاب‌شده در دسترس نیست.")
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "مهلت ثبت شد.")
            return redirect(
                "deadlines_panel:deadline_detail",
                deadline_id=deadline.pk,
            )
    return render(
        request,
        "deadlines/form.html",
        {"form": form, "is_create": True},
    )


@login_required
@never_cache
@require_GET
def deadline_detail(request, deadline_id):
    identity = _lawyer_identity(request)
    deadline = _get_deadline(identity, deadline_id)
    status_form = DeadlineStatusForm(initial={"status": deadline.status})
    return render(
        request,
        "deadlines/detail.html",
        {"deadline": deadline, "status_form": status_form},
    )


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def deadline_edit(request, deadline_id):
    identity = _lawyer_identity(request)
    deadline = _get_deadline(identity, deadline_id)
    form = DeadlineForm(
        request.POST or None,
        identity=identity,
        deadline=deadline,
    )
    if request.method == "POST" and form.is_valid():
        try:
            deadline = update_deadline(
                identity=identity,
                deadline_id=deadline.pk,
                case_id=form.cleaned_data["case"].pk,
                title=form.cleaned_data["title"],
                description=form.cleaned_data["description"],
                due_at=form.cleaned_data["due_at"],
                priority=form.cleaned_data["priority"],
                status=form.cleaned_data["status"],
            )
        except Deadline.DoesNotExist as error:
            raise Http404 from error
        except Case.DoesNotExist:
            form.add_error("case", "پروندهٔ انتخاب‌شده در دسترس نیست.")
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "مهلت ویرایش شد.")
            return redirect(
                "deadlines_panel:deadline_detail",
                deadline_id=deadline.pk,
            )
    return render(
        request,
        "deadlines/form.html",
        {"form": form, "is_create": False, "deadline": deadline},
    )


@login_required
@never_cache
@require_POST
def deadline_status(request, deadline_id):
    identity = _lawyer_identity(request)
    deadline = _get_deadline(identity, deadline_id)
    form = DeadlineStatusForm(request.POST)
    if not form.is_valid():
        messages.error(request, "وضعیت انتخاب‌شده معتبر نیست.")
        return redirect(
            "deadlines_panel:deadline_detail",
            deadline_id=deadline.pk,
        )
    try:
        change_deadline_status(
            identity=identity,
            deadline_id=deadline.pk,
            status=form.cleaned_data["status"],
        )
    except Deadline.DoesNotExist as error:
        raise Http404 from error
    except ValidationError:
        messages.error(request, "تغییر وضعیت انجام نشد.")
    else:
        messages.success(request, "وضعیت مهلت تغییر کرد.")
    return redirect(
        "deadlines_panel:deadline_detail",
        deadline_id=deadline.pk,
    )


@login_required
@never_cache
@require_POST
def deadline_delete(request, deadline_id):
    identity = _lawyer_identity(request)
    deadline = _get_deadline(identity, deadline_id)
    try:
        soft_delete_deadline(
            identity=identity,
            deadline_id=deadline.pk,
        )
    except Deadline.DoesNotExist as error:
        raise Http404 from error
    messages.success(request, "مهلت به‌صورت منطقی حذف شد؛ دادهٔ آن پاک نشده است.")
    return redirect("deadlines_panel:deadline_list")
