from django.conf import settings
from django.contrib import messages
from django.contrib.auth import (
    authenticate,
    login,
    logout,
    update_session_auth_hash,
)
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from apps.accounts.forms import (
    LawyerFactorForm,
    LawyerPasswordForm,
    OTPRequestForm,
    OTPVerifyForm,
    RecoveryCodeRegenerationForm,
    TOTPSetupForm,
)
from apps.accounts.models import TotpDevice, User
from apps.accounts.proxy import get_client_ip
from apps.accounts.security import totp_uri
from apps.accounts.services import (
    OTPDeliveryUnavailable,
    RateLimitExceeded,
    authenticate_client_otp,
    confirm_totp_device,
    get_or_create_totp_device,
    replace_recovery_codes,
    request_client_otp,
    run_login_attempt,
    verify_lawyer_factor,
    verify_lawyer_totp,
)

LAWYER_PENDING_KEY = "pending_lawyer_user_id"
LAWYER_EXPIRY_KEY = "pending_lawyer_expires"
LAWYER_NEXT_KEY = "pending_lawyer_next"
LAWYER_PENDING_TTL = 10 * 60


def _safe_redirect(request, candidate, fallback):
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return fallback


def _client_login_context(request, request_form, verify_form, *, code=None):
    return {
        "request_form": request_form,
        "verify_form": verify_form,
        "pending_mobile": request.session.get("pending_client_mobile"),
        "debug_otp": code if settings.DEBUG else None,
        "next": request.session.get("pending_client_next", ""),
    }


@never_cache
@require_http_methods(["GET", "POST"])
def client_login(request):
    if request.user.is_authenticated:
        if getattr(request.user, "role", None) == User.Role.CLIENT:
            return redirect("client_profile")
        raise PermissionDenied

    request_form = OTPRequestForm()
    verify_form = OTPVerifyForm()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "request_otp":
            request_form = OTPRequestForm(request.POST)
            if request_form.is_valid():
                mobile = request_form.cleaned_data["mobile"]
                try:
                    code = request_client_otp(
                        mobile,
                        requester_ip=get_client_ip(request),
                    )
                except RateLimitExceeded:
                    messages.error(request, "درخواست‌های ورود بیش از حد مجاز است. کمی بعد دوباره تلاش کنید.")
                    return render(
                        request,
                        "accounts/client_login.html",
                        _client_login_context(request, request_form, verify_form),
                        status=429,
                    )
                except OTPDeliveryUnavailable:
                    messages.error(request, "در حال حاضر امکان ارسال کد ورود وجود ندارد.")
                    return render(
                        request,
                        "accounts/client_login.html",
                        _client_login_context(request, request_form, verify_form),
                        status=503,
                    )

                request.session["pending_client_mobile"] = mobile
                request.session["pending_client_next"] = request.POST.get("next", "")
                request.session.set_expiry(LAWYER_PENDING_TTL)
                if code is None:
                    messages.success(
                        request,
                        "اگر شماره واجد شرایط باشد، کد ورود برای آن ارسال می‌شود.",
                    )
                context = _client_login_context(
                    request,
                    OTPRequestForm(initial={"mobile": mobile}),
                    verify_form,
                    code=code,
                )
                return render(request, "accounts/client_login.html", context)
        elif action == "verify_otp":
            verify_form = OTPVerifyForm(request.POST)
            mobile = request.session.get("pending_client_mobile")
            if not mobile:
                verify_form.add_error(None, "نشست درخواست ورود منقضی شده است. دوباره درخواست کد کنید.")
            elif verify_form.is_valid():
                user = authenticate_client_otp(
                    mobile,
                    verify_form.cleaned_data["code"],
                    full_name=verify_form.cleaned_data["full_name"],
                    contact_email=verify_form.cleaned_data["contact_email"],
                )
                if user is not None:
                    destination = _safe_redirect(
                        request,
                        request.session.pop("pending_client_next", ""),
                        reverse("client_profile"),
                    )
                    request.session.pop("pending_client_mobile", None)
                    login(
                        request,
                        user,
                        backend="django.contrib.auth.backends.ModelBackend",
                    )
                    request.session.set_expiry(settings.SESSION_COOKIE_AGE)
                    return redirect(destination)
                verify_form.add_error(None, "کد معتبر نیست یا درخواست ورود منقضی شده است.")
        else:
            raise PermissionDenied

    return render(
        request,
        "accounts/client_login.html",
        _client_login_context(request, request_form, verify_form),
    )


def _set_pending_lawyer(request, user, next_url):
    request.session[LAWYER_PENDING_KEY] = str(user.pk)
    request.session[LAWYER_EXPIRY_KEY] = int(timezone.now().timestamp()) + LAWYER_PENDING_TTL
    request.session[LAWYER_NEXT_KEY] = _safe_redirect(
        request,
        next_url,
        reverse("security_settings"),
    )
    request.session.set_expiry(LAWYER_PENDING_TTL)


def _get_pending_lawyer(request):
    user_id = request.session.get(LAWYER_PENDING_KEY)
    expires = request.session.get(LAWYER_EXPIRY_KEY)
    if not user_id or not expires or expires <= int(timezone.now().timestamp()):
        request.session.pop(LAWYER_PENDING_KEY, None)
        request.session.pop(LAWYER_EXPIRY_KEY, None)
        request.session.pop(LAWYER_NEXT_KEY, None)
        return None
    return User.objects.filter(
        pk=user_id,
        role=User.Role.LAWYER,
        is_active=True,
    ).first()


def _activate_lawyer_session(request, user):
    destination = request.session.pop(LAWYER_NEXT_KEY, "")
    for key in (LAWYER_PENDING_KEY, LAWYER_EXPIRY_KEY):
        request.session.pop(key, None)
    login(
        request,
        user,
        backend="django.contrib.auth.backends.ModelBackend",
    )
    request.session["lawyer_mfa_user_id"] = str(user.pk)
    request.session.set_expiry(settings.SESSION_COOKIE_AGE)
    messages.success(request, "ورود ایمن انجام شد.")
    return _safe_redirect(request, destination, reverse("security_settings"))


def _complete_lawyer_login(request, user):
    return redirect(_activate_lawyer_session(request, user))


@never_cache
@require_http_methods(["GET", "POST"])
def lawyer_login(request):
    if request.user.is_authenticated:
        if getattr(request.user, "role", None) != User.Role.LAWYER:
            raise PermissionDenied
        if request.session.get("lawyer_mfa_user_id") == str(request.user.pk):
            return redirect("security_settings")
        _set_pending_lawyer(
            request,
            request.user,
            request.GET.get("next", ""),
        )

    pending_user = _get_pending_lawyer(request)
    if pending_user is not None:
        device = TotpDevice.objects.filter(user=pending_user).first()
        if device is None or device.confirmed_at is None:
            return redirect("lawyer_totp_setup")
        factor_form = LawyerFactorForm(request.POST or None)
        if request.method == "POST":
            if factor_form.is_valid():
                allowed, verified = run_login_attempt(
                    pending_user.mobile,
                    lambda: verify_lawyer_factor(
                        pending_user,
                        factor_form.cleaned_data["token"],
                    ),
                )
                if not allowed:
                    factor_form.add_error(None, "تلاش‌های ورود بیش از حد مجاز است.")
                elif verified:
                    return _complete_lawyer_login(request, pending_user)
                else:
                    factor_form.add_error(None, "کد تأیید یا بازیابی معتبر نیست.")
        return render(
            request,
            "accounts/lawyer_login.html",
            {"factor_form": factor_form, "factor_required": True},
        )

    password_form = LawyerPasswordForm(request.POST or None)
    if request.method == "POST" and password_form.is_valid():
        mobile = password_form.cleaned_data["mobile"]

        def verify_password():
            user = authenticate(
                request,
                username=mobile,
                password=password_form.cleaned_data["password"],
            )
            if (
                user is None
                or user.role != User.Role.LAWYER
                or not user.is_active
            ):
                return None
            return user

        allowed, user = run_login_attempt(
            mobile,
            verify_password,
            reset_on_success=False,
        )
        if not allowed:
            password_form.add_error(None, "تلاش‌های ورود بیش از حد مجاز است.")
        elif user is None:
            password_form.add_error(None, "اطلاعات ورود معتبر نیست.")
        else:
            _set_pending_lawyer(
                request,
                user,
                request.POST.get("next") or request.GET.get("next", ""),
            )
            device = TotpDevice.objects.filter(user=user).first()
            if device is None or device.confirmed_at is None:
                return redirect("lawyer_totp_setup")
            return render(
                request,
                "accounts/lawyer_login.html",
                {
                    "factor_form": LawyerFactorForm(),
                    "factor_required": True,
                },
            )

    return render(
        request,
        "accounts/lawyer_login.html",
        {"password_form": password_form, "factor_required": False},
    )


@never_cache
@require_http_methods(["GET", "POST"])
def lawyer_totp_setup(request):
    if request.user.is_authenticated:
        if getattr(request.user, "role", None) != User.Role.LAWYER:
            raise PermissionDenied
        if request.session.get("lawyer_mfa_user_id") == str(request.user.pk):
            return redirect("security_settings")
        if not request.session.get(LAWYER_PENDING_KEY):
            _set_pending_lawyer(request, request.user, request.GET.get("next", ""))

    user = _get_pending_lawyer(request)
    if user is None:
        return redirect("lawyer_login")

    device, secret = get_or_create_totp_device(user)
    if device.confirmed_at is not None:
        return redirect("lawyer_login")

    form = TOTPSetupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        allowed, recovery_codes = run_login_attempt(
            user.mobile,
            lambda: confirm_totp_device(device, form.cleaned_data["token"]),
        )
        if not allowed:
            form.add_error(None, "تلاش‌های ورود بیش از حد مجاز است.")
        elif recovery_codes is not None:
            _activate_lawyer_session(request, user)
            return render(
                request,
                "accounts/totp_setup_complete.html",
                {"recovery_codes": recovery_codes},
            )
        else:
            form.add_error("token", "کد تأیید معتبر نیست یا قبلاً استفاده شده است.")

    return render(
        request,
        "accounts/totp_setup.html",
        {
            "form": form,
            "secret": secret,
            "provisioning_uri": totp_uri(secret, user.mobile),
        },
    )


@login_required(login_url="lawyer_login")
@never_cache
@require_http_methods(["GET", "POST"])
def security_settings(request):
    if getattr(request.user, "role", None) != User.Role.LAWYER:
        raise PermissionDenied

    password_form = PasswordChangeForm(request.user)
    recovery_form = RecoveryCodeRegenerationForm()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "change_password":
            password_form = PasswordChangeForm(request.user, request.POST)
            if password_form.is_valid():
                user = password_form.save()
                update_session_auth_hash(request, user)
                messages.success(request, "گذرواژه تغییر کرد.")
                return redirect("security_settings")
        elif action == "regenerate_recovery_codes":
            recovery_form = RecoveryCodeRegenerationForm(request.POST)
            if recovery_form.is_valid():

                def verify_and_replace_codes():
                    if not request.user.check_password(
                        recovery_form.cleaned_data["current_password"]
                    ):
                        return None
                    if not verify_lawyer_totp(
                        request.user,
                        recovery_form.cleaned_data["token"],
                    ):
                        return None
                    return replace_recovery_codes(request.user)

                allowed, recovery_codes = run_login_attempt(
                    request.user.mobile,
                    verify_and_replace_codes,
                )
                if not allowed:
                    recovery_form.add_error(None, "تلاش‌های امنیتی بیش از حد مجاز است.")
                elif recovery_codes is not None:
                    return render(
                        request,
                        "accounts/recovery_codes.html",
                        {"recovery_codes": recovery_codes},
                    )
                else:
                    recovery_form.add_error(None, "اطلاعات تأیید معتبر نیست.")
        else:
            raise PermissionDenied

    return render(
        request,
        "accounts/security.html",
        {
            "password_form": password_form,
            "recovery_form": recovery_form,
        },
    )


@require_POST
def logout_view(request):
    logout(request)
    return redirect("client_login")
