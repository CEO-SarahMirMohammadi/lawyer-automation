import re

from django import forms

from apps.accounts.phone import normalize_mobile


class OTPRequestForm(forms.Form):
    mobile = forms.CharField(
        label="شماره موبایل",
        max_length=32,
        widget=forms.TextInput(
            attrs={"autocomplete": "tel", "inputmode": "tel", "dir": "ltr"}
        ),
    )

    def clean_mobile(self):
        return normalize_mobile(self.cleaned_data["mobile"])


class OTPVerifyForm(forms.Form):
    code = forms.CharField(
        label="کد یک‌بارمصرف",
        min_length=6,
        max_length=6,
        widget=forms.TextInput(
            attrs={"autocomplete": "one-time-code", "inputmode": "numeric", "dir": "ltr"}
        ),
    )
    full_name = forms.CharField(
        label="نام و نام خانوادگی",
        max_length=200,
    )
    contact_email = forms.EmailField(
        label="ایمیل تماس (اختیاری)",
        required=False,
    )

    def clean_code(self):
        code = self.cleaned_data["code"]
        if not re.fullmatch(r"[0-9]{6}", code):
            raise forms.ValidationError("کد واردشده معتبر نیست.")
        return code


class LawyerPasswordForm(forms.Form):
    mobile = forms.CharField(
        label="شماره موبایل وکیل",
        max_length=32,
        widget=forms.TextInput(attrs={"autocomplete": "username", "dir": "ltr"}),
    )
    password = forms.CharField(
        label="گذرواژه",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    def clean_mobile(self):
        return normalize_mobile(self.cleaned_data["mobile"])


class LawyerFactorForm(forms.Form):
    token = forms.CharField(
        label="کد تأیید یا کد بازیابی",
        max_length=32,
        widget=forms.TextInput(
            attrs={"autocomplete": "one-time-code", "inputmode": "numeric", "dir": "ltr"}
        ),
    )

    def clean_token(self):
        return self.cleaned_data["token"].strip()


class TOTPSetupForm(forms.Form):
    token = forms.CharField(
        label="کد برنامهٔ تأیید هویت",
        min_length=6,
        max_length=6,
        widget=forms.TextInput(
            attrs={"autocomplete": "one-time-code", "inputmode": "numeric", "dir": "ltr"}
        ),
    )

    def clean_token(self):
        token = self.cleaned_data["token"]
        if not re.fullmatch(r"[0-9]{6}", token):
            raise forms.ValidationError("کد واردشده معتبر نیست.")
        return token


class RecoveryCodeRegenerationForm(forms.Form):
    current_password = forms.CharField(
        label="گذرواژهٔ فعلی",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
    token = forms.CharField(
        label="کد تأیید فعلی",
        min_length=6,
        max_length=6,
        widget=forms.TextInput(
            attrs={"autocomplete": "one-time-code", "inputmode": "numeric", "dir": "ltr"}
        ),
    )
