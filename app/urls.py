from django.urls import path

from app import views

urlpatterns = [
    path("", views.homepage, name="homepage"),
    path("healthz", views.healthz, name="healthz"),
]
