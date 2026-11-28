from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.selectors import (
    get_authenticated_client_identity,
    get_authenticated_lawyer_identity,
)
from apps.archive.models import Document, DocumentVersion
from apps.archive.crypto import ArchiveIntegrityError
from apps.archive.services import (
    ArchiveMutationConflict,
    ArchiveEncryptionUnavailable,
    TrashRecoveryExpired,
    change_document_visibility,
    download_client_document,
    download_document,
    get_document_for_client,
    get_document_for_lawyer,
    list_case_documents_for_client,
    list_case_documents_for_lawyer,
    list_trash_for_lawyer,
    record_client_document_view,
    record_document_view,
    restore_document,
    restore_document_version,
    trash_document,
    upload_document,
    upload_document_version,
)
from apps.archive.storage import ArchiveStorageUnavailable
from apps.archive.validation import InvalidDocument
from apps.cases.models import Case
from apps.cases.services import get_case_for_lawyer


def _lawyer_identity(request):
    identity = get_authenticated_lawyer_identity(request.user)
    if identity is None:
        raise PermissionDenied
    return identity


def _client_identity(request):
    identity = get_authenticated_client_identity(request.user)
    if identity is None:
        raise PermissionDenied
    return identity


class ArchiveFileResponse(FileResponse):
    def __init__(self, file_object, *, cleanup, **kwargs):
        self._archive_cleanup = cleanup
        self._archive_cleanup_done = False
        super().__init__(file_object, **kwargs)

    def close(self):
        try:
            super().close()
        finally:
            if not self._archive_cleanup_done:
                self._archive_cleanup_done = True
                self._archive_cleanup.close()


@login_required
@never_cache
@require_GET
def case_documents(request, case_id):
    identity = _lawyer_identity(request)
    try:
        case = get_case_for_lawyer(identity=identity, case_id=case_id)
    except Case.DoesNotExist as error:
        raise Http404 from error
    return render(
        request,
        "archive/case_documents.html",
        {
            "case": case,
            "documents": list_case_documents_for_lawyer(
                identity=identity,
                case_id=case.pk,
            ),
        },
    )


@login_required
@never_cache
@require_GET
def trash_list(request):
    identity = _lawyer_identity(request)
    return render(
        request,
        "archive/trash_list.html",
        {"entries": list_trash_for_lawyer(identity=identity)},
    )


@login_required
@never_cache
@require_POST
def document_visibility(request, document_id):
    identity = _lawyer_identity(request)
    visibility = request.POST.get("visibility")
    try:
        document = change_document_visibility(
            identity=identity,
            document_id=document_id,
            visibility=visibility,
        )
    except Document.DoesNotExist as error:
        raise Http404 from error
    except ValueError:
        raise PermissionDenied
    except ArchiveMutationConflict:
        return HttpResponse("سند هم‌زمان تغییر کرده است.", status=409)
    messages.success(request, "سطح مشاهدهٔ سند به‌روزرسانی شد.")
    return redirect(
        "archive_panel:case_documents",
        case_id=document.case_id,
    )


@login_required
@never_cache
@require_POST
def document_trash(request, document_id):
    identity = _lawyer_identity(request)
    try:
        document = trash_document(identity=identity, document_id=document_id)
    except Document.DoesNotExist as error:
        raise Http404 from error
    except ArchiveMutationConflict:
        return HttpResponse("سند هم‌زمان تغییر کرده است.", status=409)
    messages.success(request, "سند به سطل زباله منتقل شد.")
    return redirect(
        "archive_panel:case_documents",
        case_id=document.case_id,
    )


@login_required
@never_cache
@require_POST
def document_restore(request, document_id):
    identity = _lawyer_identity(request)
    try:
        document = restore_document(identity=identity, document_id=document_id)
    except Document.DoesNotExist as error:
        raise Http404 from error
    except TrashRecoveryExpired:
        messages.error(request, "مهلت بازیابی عادی این سند پایان یافته است.")
        return redirect("archive_panel:trash_list")
    except ArchiveMutationConflict:
        return HttpResponse("سند هم‌زمان تغییر کرده است.", status=409)
    messages.success(request, "سند بازیابی شد.")
    return redirect(
        "archive_panel:case_documents",
        case_id=document.case_id,
    )


@login_required
@never_cache
@require_GET
def client_case_documents(request, case_id):
    identity = _client_identity(request)
    try:
        documents = list_case_documents_for_client(
            identity=identity,
            case_id=case_id,
        )
    except Case.DoesNotExist as error:
        raise Http404 from error
    return render(
        request,
        "archive/client_documents.html",
        {"documents": documents, "case_id": case_id},
    )


@login_required
@never_cache
@require_GET
def client_document_detail(request, document_id):
    identity = _client_identity(request)
    try:
        document = get_document_for_client(
            identity=identity,
            document_id=document_id,
        )
    except Document.DoesNotExist as error:
        raise Http404 from error
    record_client_document_view(identity=identity, document=document)
    return render(request, "archive/client_document.html", {"document": document})


@login_required
@never_cache
@require_GET
def document_detail(request, document_id):
    identity = _lawyer_identity(request)
    try:
        document = get_document_for_lawyer(
            identity=identity,
            document_id=document_id,
        )
    except Document.DoesNotExist as error:
        raise Http404 from error
    record_document_view(identity=identity, document=document)
    return render(
        request,
        "archive/document_detail.html",
        {
            "document": document,
            "versions": document.versions.order_by("-version_number"),
        },
    )


@login_required
@never_cache
@require_POST
def document_version_restore(request, document_id, version_id):
    identity = _lawyer_identity(request)
    try:
        document = restore_document_version(
            identity=identity,
            document_id=document_id,
            version_id=version_id,
        )
    except (Document.DoesNotExist, DocumentVersion.DoesNotExist) as error:
        raise Http404 from error
    except (ArchiveIntegrityError, ArchiveStorageUnavailable):
        return HttpResponse(
            "نسخهٔ انتخاب‌شده قابل تأیید یا بازیابی نیست.",
            status=503,
            content_type="text/plain; charset=utf-8",
        )
    except ArchiveMutationConflict:
        return HttpResponse("سند هم‌زمان تغییر کرده است.", status=409)
    messages.success(request, "نسخهٔ انتخاب‌شده بازیابی شد.")
    return redirect(
        "archive_panel:document_detail",
        document_id=document.pk,
    )


def _file_response(download):
    try:
        file_object = download.plaintext.path.open("rb")
    except OSError:
        download.close()
        return HttpResponse(
            "محتوای سند در دسترس نیست.",
            status=503,
            content_type="text/plain; charset=utf-8",
        )
    try:
        return ArchiveFileResponse(
            file_object,
            cleanup=download,
            as_attachment=True,
            filename=download.filename,
            content_type=download.content_type,
        )
    except Exception:
        file_object.close()
        download.close()
        raise


@login_required
@never_cache
@require_POST
def document_download(request, document_id):
    identity = _lawyer_identity(request)
    try:
        download = download_document(identity=identity, document_id=document_id)
    except Document.DoesNotExist as error:
        raise Http404 from error
    except (
        ArchiveEncryptionUnavailable,
        ArchiveStorageUnavailable,
        ArchiveIntegrityError,
    ):
        return HttpResponse(
            "محتوای سند در دسترس یا قابل تأیید نیست.",
            status=503,
            content_type="text/plain; charset=utf-8",
        )
    return _file_response(download)


@login_required
@never_cache
@require_POST
def client_document_download(request, document_id):
    identity = _client_identity(request)
    try:
        download = download_client_document(
            identity=identity,
            document_id=document_id,
        )
    except Document.DoesNotExist as error:
        raise Http404 from error
    except (
        ArchiveEncryptionUnavailable,
        ArchiveStorageUnavailable,
        ArchiveIntegrityError,
    ):
        return HttpResponse(
            "محتوای سند در دسترس یا قابل تأیید نیست.",
            status=503,
            content_type="text/plain; charset=utf-8",
        )
    return _file_response(download)


def _upload_error_response(request):
    error = getattr(request, "archive_upload_error", None)
    if error == "upload_too_large":
        return HttpResponse(
            "اندازهٔ فایل از سقف 100 MiB بیشتر است.",
            status=413,
            content_type="text/plain; charset=utf-8",
        )
    if error == "storage_unavailable":
        return HttpResponse(
            "فضای خصوصی بارگذاری در دسترس نیست.",
            status=503,
            content_type="text/plain; charset=utf-8",
        )
    if error == "invalid_upload_fields":
        return HttpResponse(
            "در هر درخواست فقط یک فایل با فیلد مجاز پذیرفته می‌شود.",
            status=400,
            content_type="text/plain; charset=utf-8",
        )
    if error == "upload_interrupted":
        return HttpResponse(
            "دریافت فایل کامل نشد.",
            status=400,
            content_type="text/plain; charset=utf-8",
        )
    if error == "upload_authentication_required":
        return HttpResponse(
            "برای بارگذاری، ورود و تأیید هویت وکیل لازم است.",
            status=403,
            content_type="text/plain; charset=utf-8",
        )
    return None


def _handle_archive_upload(request, operation, *, case_id):
    try:
        uploaded_file = request.FILES.get("file")
        failure = _upload_error_response(request)
        if failure is not None:
            return failure
        if uploaded_file is None:
            return HttpResponse(
                "فایلی برای بارگذاری انتخاب نشده است.",
                status=400,
                content_type="text/plain; charset=utf-8",
            )
        try:
            document = operation(uploaded_file)
        except InvalidDocument as error:
            return HttpResponse(
                str(error),
                status=400,
                content_type="text/plain; charset=utf-8",
            )
        except (
            ArchiveEncryptionUnavailable,
            ArchiveStorageUnavailable,
            ArchiveIntegrityError,
            OSError,
        ):
            return HttpResponse(
                "سند به‌صورت امن ذخیره نشد.",
                status=503,
                content_type="text/plain; charset=utf-8",
            )
        messages.success(request, "سند با رمزنگاری آرشیو ذخیره شد.")
        return redirect(
            "archive_panel:case_documents",
            case_id=case_id or document.case_id,
        )
    finally:
        files = getattr(request, "_files", None)
        if files is not None:
            for uploaded_file in files.values():
                uploaded_file.close()


@login_required
@never_cache
@require_POST
def document_upload(request, case_id):
    identity = _lawyer_identity(request)
    try:
        case = get_case_for_lawyer(identity=identity, case_id=case_id)
    except Case.DoesNotExist as error:
        raise Http404 from error
    return _handle_archive_upload(
        request,
        lambda uploaded_file: upload_document(
            identity=identity,
            case_id=case.pk,
            uploaded_file=uploaded_file,
        ),
        case_id=case.pk,
    )


@login_required
@never_cache
@require_POST
def document_version_upload(request, document_id):
    identity = _lawyer_identity(request)
    try:
        document = get_document_for_lawyer(
            identity=identity,
            document_id=document_id,
        )
    except Document.DoesNotExist as error:
        raise Http404 from error
    return _handle_archive_upload(
        request,
        lambda uploaded_file: upload_document_version(
            identity=identity,
            document_id=document.pk,
            uploaded_file=uploaded_file,
        ),
        case_id=document.case_id,
    )
