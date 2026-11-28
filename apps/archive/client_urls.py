from django.urls import path

from apps.archive import views

app_name = "archive"

urlpatterns = [
    path(
        "<uuid:case_id>/files/",
        views.client_case_documents,
        name="client_case_documents",
    ),
    path(
        "documents/<uuid:document_id>/",
        views.client_document_detail,
        name="client_document_detail",
    ),
    path(
        "documents/<uuid:document_id>/download/",
        views.client_document_download,
        name="client_document_download",
    ),
]
