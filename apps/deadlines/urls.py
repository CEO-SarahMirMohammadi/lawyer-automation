from django.urls import path

from apps.deadlines import views

app_name = "deadlines"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("Deadlines/", views.deadline_list, name="deadline_list"),
    path("Deadlines/new/", views.deadline_create, name="deadline_create"),
    path(
        "Deadlines/<uuid:deadline_id>/",
        views.deadline_detail,
        name="deadline_detail",
    ),
    path(
        "Deadlines/<uuid:deadline_id>/edit/",
        views.deadline_edit,
        name="deadline_edit",
    ),
    path(
        "Deadlines/<uuid:deadline_id>/status/",
        views.deadline_status,
        name="deadline_status",
    ),
    path(
        "Deadlines/<uuid:deadline_id>/delete/",
        views.deadline_delete,
        name="deadline_delete",
    ),
]
