import hashlib
import hmac
import ipaddress
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import connection, transaction
from django.db.models import Case, DateTimeField, F, Q, Value, When
from django.utils import timezone
from django.utils.module_loading import import_string

from apps.accounts.delivery import OTPDeliveryError, OTPDeliveryUnavailable
from apps.accounts.models import (
    LoginAttempt,
    OTPChallenge,
    OTPRequestAttempt,
    RecoveryCode,
    TotpDevice,
    User,
)
from apps.accounts.phone import normalize_mobile
from apps.accounts.security import (
    decrypt_totp_secret,
    encrypt_totp_secret,
    matching_totp_counter,
    new_totp_secret,
)

OTP_TTL = timedelta(minutes=5)
RATE_WINDOW = timedelta(minutes=15)
OTP_REQUEST_LIMIT = 3
OTP_IP_REQUEST_LIMIT = 10
OTP_GLOBAL_REQUEST_LIMIT = 100
LOGIN_FAILURE_LIMIT = 5


class RateLimitExceeded(Exception):
    pass


def is_login_locked(mobile, now=None):
    now = now or timezone.now()
    normalized = normalize_mobile(mobile)
    recent_failures = LoginAttempt.objects.filter(
        mobile=normalized,
        succeeded=False,
        attempted_at__gte=now - RATE_WINDOW,
    ).count()
    return recent_failures >= LOGIN_FAILURE_LIMIT


def record_login_attempt(mobile, succeeded):
    LoginAttempt.objects.create(
        mobile=normalize_mobile(mobile),
        succeeded=succeeded,
    )


def _reset_failed_login_attempts(mobile):
    LoginAttempt.objects.filter(
        mobile=normalize_mobile(mobile),
        succeeded=False,
    ).delete()


def _auth_lock_id(scope, identity):
    message = f"lawyer-auto:auth-lock\0{scope}\0{identity}".encode("utf-8")
    digest = hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        message,
        hashlib.sha256,
    ).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


def _acquire_auth_locks(*lock_specs):
    if not connection.in_atomic_block:
        raise RuntimeError("Authentication locks require an active transaction.")
    if connection.vendor == "sqlite":
        return
    if connection.vendor != "postgresql":
        raise RuntimeError("Authentication locks require SQLite or PostgreSQL.")

    lock_ids = sorted(
        {_auth_lock_id(scope, identity) for scope, identity in lock_specs}
    )
    with connection.cursor() as cursor:
        for lock_id in lock_ids:
            cursor.execute("SELECT pg_advisory_xact_lock(%s::bigint)", [lock_id])


def _record_successful_login(mobile):
    normalized = normalize_mobile(mobile)
    with transaction.atomic():
        _acquire_auth_locks(("login", normalized))
        _reset_failed_login_attempts(normalized)
        LoginAttempt.objects.create(mobile=normalized, succeeded=True)


def run_login_attempt(mobile, verify, *, reset_on_success=True):
    normalized = normalize_mobile(mobile)
    with transaction.atomic():
        _acquire_auth_locks(("login", normalized))
        now = timezone.now()
        attempt = LoginAttempt.objects.create(
            mobile=normalized,
            succeeded=True,
        )
        if is_login_locked(normalized, now):
            attempt.delete()
            return False, None

        result = verify()
        if result and reset_on_success:
            _reset_failed_login_attempts(normalized)
        updated = LoginAttempt.objects.filter(pk=attempt.pk).update(
            succeeded=bool(result)
        )
        if updated != 1:
            raise RuntimeError("Login attempt reservation was lost.")
        return True, result


def _delivery_backend():
    if settings.DEBUG:
        return None
    backend_path = settings.OTP_DELIVERY_BACKEND
    if not backend_path:
        raise OTPDeliveryUnavailable(
            "No production OTP delivery backend is configured."
        )
    return import_string(backend_path)()


def _hash_requester_ip(requester_ip):
    try:
        normalized_ip = str(ipaddress.ip_address(requester_ip))
    except (TypeError, ValueError):
        normalized_ip = "unknown"
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        normalized_ip.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def request_client_otp(mobile, now=None, *, requester_ip="unknown"):
    normalized = normalize_mobile(mobile)
    supplied_now = now
    now = now or timezone.now()
    backend = _delivery_backend()
    ip_hash = _hash_requester_ip(requester_ip)

    with transaction.atomic():
        _acquire_auth_locks(("otp-global", ""), ("login", normalized))
        if supplied_now is None:
            now = timezone.now()
        window_start = now - RATE_WINDOW
        OTPRequestAttempt.objects.filter(created_at__lt=window_start).delete()
        OTPRequestAttempt.objects.create(ip_hash=ip_hash)

        if is_login_locked(normalized, now):
            raise RateLimitExceeded

        recent_mobile_requests = OTPChallenge.objects.filter(
            mobile=normalized,
            created_at__gte=window_start,
        ).count()
        recent_ip_requests = OTPRequestAttempt.objects.filter(
            ip_hash=ip_hash,
            created_at__gte=window_start,
        ).count()
        recent_global_requests = OTPChallenge.objects.filter(
            created_at__gte=window_start,
        ).count()
        if (
            recent_mobile_requests >= OTP_REQUEST_LIMIT
            or recent_ip_requests > OTP_IP_REQUEST_LIMIT
            or recent_global_requests >= OTP_GLOBAL_REQUEST_LIMIT
        ):
            raise RateLimitExceeded

        OTPChallenge.objects.filter(
            mobile=normalized,
            consumed_at__isnull=True,
        ).update(consumed_at=now)

        code = f"{secrets.randbelow(1_000_000):06d}"
        challenge = OTPChallenge.objects.create(
            mobile=normalized,
            code_hash=make_password(code),
            expires_at=now + OTP_TTL,
        )

    if backend is not None:
        try:
            backend.send_otp(normalized, code)
        except OTPDeliveryError as error:
            consumed = OTPChallenge.objects.filter(
                pk=challenge.pk,
                consumed_at__isnull=True,
            ).update(consumed_at=timezone.now())
            if consumed != 1:
                raise OTPDeliveryUnavailable(
                    "OTP delivery failed and the challenge could not be invalidated."
                ) from error
            raise OTPDeliveryUnavailable(
                "The configured OTP delivery backend failed."
            ) from error
        return None
    return code


def _verify_and_consume_challenge(mobile, code, now):
    challenge = (
        OTPChallenge.objects.filter(mobile=mobile, consumed_at__isnull=True)
        .order_by("-created_at")
        .first()
    )
    if (
        challenge is None
        or challenge.expires_at <= now
        or challenge.attempts >= LOGIN_FAILURE_LIMIT
        or is_login_locked(mobile, now)
        or not isinstance(code, str)
    ):
        return False

    challenge_filter = OTPChallenge.objects.filter(
        pk=challenge.pk,
        consumed_at__isnull=True,
        expires_at__gt=now,
        attempts__lt=LOGIN_FAILURE_LIMIT,
    )
    if check_password(code, challenge.code_hash):
        consumed = challenge_filter.update(consumed_at=now)
        return consumed == 1

    failed_attempt = challenge_filter.update(
        attempts=F("attempts") + 1,
        consumed_at=Case(
            When(
                attempts=LOGIN_FAILURE_LIMIT - 1,
                then=Value(now),
            ),
            default=F("consumed_at"),
            output_field=DateTimeField(),
        ),
    )
    if failed_attempt == 1:
        LoginAttempt.objects.create(mobile=mobile, succeeded=False)
    return False


def authenticate_client_otp(
    mobile,
    code,
    *,
    full_name,
    contact_email="",
    now=None,
):
    normalized = normalize_mobile(mobile)
    supplied_now = now
    now = now or timezone.now()
    with transaction.atomic():
        _acquire_auth_locks(("login", normalized))
        if supplied_now is None:
            now = timezone.now()
        reservation = None
        if connection.vendor == "sqlite":
            reservation = LoginAttempt.objects.create(
                mobile=normalized,
                succeeded=True,
            )
        try:
            verified = _verify_and_consume_challenge(normalized, code, now)
        finally:
            if reservation is not None:
                reservation.delete()

    if not verified:
        return None

    user = User.objects.filter(mobile=normalized).first()
    if user is not None:
        if user.role != User.Role.CLIENT or not user.is_active:
            return None
        _record_successful_login(normalized)
        return user

    from apps.clients.services import (
        RegistrationProfileLinkUnavailable,
        create_client_profile,
        get_registration_profile_id,
        link_registration_profile,
    )
    from apps.accounts.selectors import _issue_active_client_identity

    profile_id = get_registration_profile_id(normalized)
    if profile_id is None:
        with transaction.atomic():
            user = User.objects.create_user(mobile=normalized)
            identity = _issue_active_client_identity(user)
            if identity is None:
                raise RuntimeError("New client identity could not be resolved.")
            create_client_profile(
                identity=identity,
                full_name=full_name,
                contact_email=contact_email,
            )
            _record_successful_login(normalized)
        return user

    try:
        with transaction.atomic():
            user = User.objects.create_user(mobile=normalized)
            identity = _issue_active_client_identity(user)
            if identity is None:
                raise RuntimeError("New client identity could not be resolved.")
            link_registration_profile(
                profile_id=profile_id,
                identity=identity,
            )
    except RegistrationProfileLinkUnavailable:
        return None
    _record_successful_login(normalized)
    return user


def get_or_create_totp_device(user):
    secret = new_totp_secret()
    encrypted_secret, key_version = encrypt_totp_secret(secret, user.pk)
    device, created = TotpDevice.objects.get_or_create(
        user=user,
        defaults={
            "encrypted_secret": encrypted_secret,
            "key_version": key_version,
        },
    )
    if created:
        return device, secret
    return (
        device,
        decrypt_totp_secret(
            device.encrypted_secret,
            user.pk,
            device.key_version,
        ),
    )


def _claim_totp_counter(device, counter, now):
    return (
        TotpDevice.objects.filter(
            pk=device.pk,
            user_id=device.user_id,
            confirmed_at__isnull=False,
            key_version=device.key_version,
            encrypted_secret=device.encrypted_secret,
        )
        .filter(
            Q(last_accepted_timestep__isnull=True)
            | Q(last_accepted_timestep__lt=counter)
        )
        .update(
            last_accepted_timestep=counter,
            updated_at=now,
        )
        == 1
    )


def verify_lawyer_totp(user, token):
    if not isinstance(token, str):
        return False
    device = TotpDevice.objects.filter(
        user=user,
        confirmed_at__isnull=False,
    ).first()
    if device is None:
        return False
    secret = decrypt_totp_secret(
        device.encrypted_secret,
        user.pk,
        device.key_version,
    )
    counter = matching_totp_counter(secret, token.strip())
    return counter is not None and _claim_totp_counter(
        device,
        counter,
        timezone.now(),
    )


def verify_lawyer_factor(user, token):
    if not isinstance(token, str):
        return False
    device = TotpDevice.objects.filter(
        user=user,
        confirmed_at__isnull=False,
    ).first()
    if device is None:
        return False

    secret = decrypt_totp_secret(
        device.encrypted_secret,
        user.pk,
        device.key_version,
    )
    normalized_token = token.strip()
    counter = matching_totp_counter(secret, normalized_token)
    if counter is not None:
        return _claim_totp_counter(device, counter, timezone.now())

    recovery_codes = RecoveryCode.objects.filter(
        user=user,
        used_at__isnull=True,
    ).only("pk", "code_hash")
    for recovery in recovery_codes:
        if check_password(normalized_token, recovery.code_hash):
            return (
                RecoveryCode.objects.filter(
                    pk=recovery.pk,
                    used_at__isnull=True,
                ).update(used_at=timezone.now())
                == 1
            )
    return False


def replace_recovery_codes(user):
    with transaction.atomic():
        RecoveryCode.objects.filter(user=user, used_at__isnull=True).delete()
        codes = [secrets.token_urlsafe(12) for _ in range(10)]
        RecoveryCode.objects.bulk_create(
            [
                RecoveryCode(user=user, code_hash=make_password(code))
                for code in codes
            ]
        )
    return codes


def confirm_totp_device(device, token):
    secret = decrypt_totp_secret(
        device.encrypted_secret,
        device.user_id,
        device.key_version,
    )
    counter = matching_totp_counter(secret, token)
    if counter is None:
        return None

    now = timezone.now()
    with transaction.atomic():
        confirmed = TotpDevice.objects.filter(
            pk=device.pk,
            user_id=device.user_id,
            confirmed_at__isnull=True,
            last_accepted_timestep__isnull=True,
            key_version=device.key_version,
            encrypted_secret=device.encrypted_secret,
        ).update(
            confirmed_at=now,
            last_accepted_timestep=counter,
            updated_at=now,
        )
        if confirmed != 1:
            return None
        return replace_recovery_codes(device.user)
