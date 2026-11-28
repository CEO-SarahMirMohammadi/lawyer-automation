from django.contrib import admin

from apps.clients.forms import ClientProfileAdminForm
from apps.clients.models import ClientProfile


@admin.register(ClientProfile)
class ClientProfileAdmin(admin.ModelAdmin):
    form = ClientProfileAdminForm
    list_display = ("full_name", "contact_email", "registration_mobile", "user")
    search_fields = ("full_name", "contact_email", "registration_mobile")
    readonly_fields = ("user",)

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser
