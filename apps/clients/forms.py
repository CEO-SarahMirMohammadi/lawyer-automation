from django import forms

from apps.accounts.phone import normalize_mobile
from apps.clients.models import ClientProfile


class ClientProfileForm(forms.ModelForm):
    class Meta:
        model = ClientProfile
        fields = ("full_name", "contact_email")
        labels = {
            "full_name": "نام و نام خانوادگی",
            "contact_email": "ایمیل تماس",
        }


class ClientProfileAdminForm(forms.ModelForm):
    registration_mobile = forms.CharField(
        label="موبایل ثبت‌نام",
        max_length=32,
        required=False,
    )

    class Meta:
        model = ClientProfile
        fields = ("full_name", "contact_email", "registration_mobile")
        labels = {
            "full_name": "نام و نام خانوادگی",
            "contact_email": "ایمیل تماس",
        }

    def clean_registration_mobile(self):
        value = self.cleaned_data.get("registration_mobile")
        if not value:
            return None
        return normalize_mobile(value)

    def clean(self):
        cleaned_data = super().clean()
        if self.instance.pk and self.instance.user_id:
            if cleaned_data.get("registration_mobile"):
                self.add_error(
                    "registration_mobile",
                    "شمارهٔ اتصال پس از ثبت حساب قابل تغییر نیست.",
                )
        elif not cleaned_data.get("registration_mobile"):
            self.add_error(
                "registration_mobile",
                "برای پیش‌ثبت‌نام موکل، شمارهٔ موبایل لازم است.",
            )
        return cleaned_data
