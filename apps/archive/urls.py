from django.urls import path

from apps.archive import views

app_name = "archive"

urlpatterns = [
    path("<uuid:case_id>/files/", views.case_documents, name="case_documents"),
    path(
        "<uuid:case_id>/files/upload/",
        views.document_upload,
        name="document_upload",
    ),
    path("documents/<uuid:document_id>/", views.document_detail, name="document_detail"),
    path(
        "documents/<uuid:document_id>/visibility/",
        views.document_visibility,
        name="document_visibility",
    ),
    path(
        "documents/<uuid:document_id>/trash/",
        views.document_trash,
        name="document_trash",
    ),
    path(
        "documents/<uuid:document_id>/restore/",
        views.document_restore,
        name="document_restore",
    ),
    path(
        "documents/<uuid:document_id>/download/",
        views.document_download,
        name="document_download",
    ),
    path(
        "documents/<uuid:document_id>/versions/<uuid:version_id>/restore/",
        views.document_version_restore,
        name="document_version_restore",
    ),
    path(
        "documents/<uuid:document_id>/versions/upload/",
        views.document_version_upload,
        name="document_version_upload",
    ),
    path(
        "documents/<uuid:document_id>/versions/<uuid:version_id>/restore/",
        views.document_version_restore,
        name="document_version_restore",
    ),
    path("trash/", views.trash_list, name="trash_list"),
]

