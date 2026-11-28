import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.accounts.phone import normalize_mobile


class ClientProfile(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="client_profile",
    )
    full_name = models.CharField(max_length=200)
    contact_email = models.EmailField(blank=True)
    registration_mobile = models.CharField(
        max_length=11,
        unique=True,
        null=True,
        blank=True,
        help_text="Temporary OTP matching value; cleared when linked to an account.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "client_profiles"
        ordering = ("full_name",)

    def clean(self):
        super().clean()
        if self.registration_mobile:
            self.registration_mobile = normalize_mobile(self.registration_mobile)
        if self.user_id and self.registration_mobile:
            raise ValidationError(
                {"registration_mobile": "شماره ثبت‌نام پس از اتصال حساب باید پاک شود."}
            )
        if not self.user_id and not self.registration_mobile:
            raise ValidationError(
                {"registration_mobile": "برای پروفایل ثبت‌نام‌نشده، شماره لازم است."}
            )

    def __str__(self):
        return f"ClientProfile {self.pk}"
