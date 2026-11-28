from django.contrib import admin

from apps.accounts.models import User


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("mobile", "role", "is_active", "created_at")
    list_filter = ("role", "is_active")
    search_fields = ("mobile",)
    fields = ("mobile", "role", "is_active", "created_at", "updated_at")
    readonly_fields = ("mobile", "role", "created_at", "updated_at")

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return False
