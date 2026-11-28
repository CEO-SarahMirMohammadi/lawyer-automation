from django.apps import AppConfig


class ArchiveConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.archive"
    label = "archive"
    verbose_name = "بایگانی اسناد"

    def ready(self):
        from django.conf import settings

        if settings.ARCHIVE_STORAGE_ROOT is not None:
            from apps.archive.uploads import cleanup_incomplete_uploads

            cleanup_incomplete_uploads()
