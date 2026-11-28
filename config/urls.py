from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("Account/", include("apps.accounts.urls")),
    path("Account/", include("apps.clients.urls")),
    path("Panel/", include("apps.accounts.panel_urls")),
    path("Panel/", include("apps.deadlines.urls", namespace="deadlines_panel")),
    path("Panel/Cases/", include("apps.cases.urls", namespace="cases_panel")),
    path("Panel/Cases/", include("apps.archive.urls", namespace="archive_panel")),
    path("Me/Cases/", include("apps.cases.client_urls", namespace="cases_client")),
    path("Me/Cases/", include("apps.archive.client_urls", namespace="archive_client")),
    path("", include("app.urls")),
]
