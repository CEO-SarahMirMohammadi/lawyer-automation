from django.urls import path

from apps.accounts import views

urlpatterns = [
    path("Security", views.security_settings, name="security_settings"),
]
