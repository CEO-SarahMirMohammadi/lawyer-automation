from django.urls import path

from apps.cases import views

app_name = "cases"

urlpatterns = [
    path("", views.client_case_list, name="case_list"),
    path("<uuid:case_id>/", views.client_case_detail, name="case_detail"),
]
