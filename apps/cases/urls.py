from django.urls import path

from apps.cases import views

app_name = "cases"

urlpatterns = [
    path("", views.lawyer_case_list, name="case_list"),
    path("new/", views.lawyer_case_create, name="case_create"),
    path("lists/", views.lawyer_case_lists, name="case_lists"),
    path(
        "lists/<uuid:value_id>/deactivate/",
        views.lawyer_case_list_deactivate,
        name="case_list_deactivate",
    ),
    path("<uuid:case_id>/", views.lawyer_case_detail, name="case_detail"),
]
