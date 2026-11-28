from urllib.parse import urlencode

from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse

from apps.accounts.phone import normalize_mobile
from apps.accounts.proxy import is_trusted_proxy
from apps.accounts.services import run_login_attempt


class TrustedProxyHeadersMiddleware:
    forwarded_headers = (
        "HTTP_X_FORWARDED_FOR",
        "HTTP_X_FORWARDED_HOST",
        "HTTP_X_FORWARDED_PORT",
        "HTTP_X_FORWARDED_PROTO",
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not is_trusted_proxy(request.META.get("REMOTE_ADDR")):
            for header in self.forwarded_headers:
                request.META.pop(header, None)
        return self.get_response(request)


class LawyerMfaMiddleware:
    protected_prefixes = ("/admin/", "/Panel/", "/Account/Profile")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if (
            user is not None
            and user.is_authenticated
            and getattr(user, "role", None) == "lawyer"
            and any(request.path.startswith(prefix) for prefix in self.protected_prefixes)
            and request.session.get("lawyer_mfa_user_id") != str(user.pk)
        ):
            login_url = reverse("lawyer_login")
            query = urlencode({"next": request.get_full_path()})
            return redirect(f"{login_url}?{query}")
        return self.get_response(request)


class AdminLoginAttemptMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (
            request.path_info != "/admin/login/"
            or request.method != "POST"
            or request.user.is_authenticated
        ):
            return self.get_response(request)

        try:
            mobile = normalize_mobile(request.POST.get("username", ""))
        except ValidationError:
            return self.get_response(request)

        response_holder = {}

        def process_admin_login():
            response_holder["response"] = self.get_response(request)
            return request.session.get("_auth_user_id") is not None

        allowed, _ = run_login_attempt(
            mobile,
            process_admin_login,
            reset_on_success=False,
        )
        if not allowed:
            return HttpResponse(
                "تعداد تلاش‌های ورود بیش از حد مجاز است.",
                status=429,
            )
        return response_holder["response"]
