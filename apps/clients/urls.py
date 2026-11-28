from django.urls import path

from apps.clients import views

urlpatterns = [
    path("Profile", views.profile, name="client_profile"),
]
