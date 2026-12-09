import base64
import ipaddress
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone as datetime_timezone
from io import StringIO
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import pyotp
from django.core.management import call_command
from django.core.management.base import CommandError
from django.core.exceptions import ImproperlyConfigured
from django.db import close_old_connections
from django.http import HttpResponse
from django.test import (
    Client,
    RequestFactory,
    TestCase,
    TransactionTestCase,
    override_settings,
)
from django.urls import reverse
from django.utils import timezone

from apps.accounts.delivery import OTPDeliveryError, OTPDeliveryUnavailable
from apps.accounts.middleware import TrustedProxyHeadersMiddleware
from apps.accounts.models import (
    LoginAttempt,
    OTPChallenge,
    OTPRequestAttempt,
    RecoveryCode,
    TotpDevice,
    User,
)
from apps.accounts.proxy import get_client_ip
from apps.accounts.security import (
    active_key_version,
    decrypt_totp_secret,
    encrypt_totp_secret,
    matching_totp_counter,
    validate_keyring,
)
from apps.accounts.services import (
    LOGIN_FAILURE_LIMIT,
    RateLimitExceeded,
    authenticate_client_otp,
    replace_recovery_codes,
    request_client_otp,
    run_login_attempt,
    verify_lawyer_factor,
)

TEST_KEY = base64.urlsafe_b64encode(bytes(range(32))).decode("ascii")
OLD_KEY = base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode("ascii")
TEST_KEYRING = json.dumps({"1": OLD_KEY, "2": TEST_KEY})


class FailingDeliveryBackend:
    def send_otp(self, mobile, code):
        raise OTPDeliveryError("Delivery is unavailable.")


@override_settings(DEBUG=True, TOTP_ENCRYPTION_KEY=TEST_KEY)
class TotpReplayTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            mobile="09121234601",
            password="Secure-test-Password-837!",
        )
        self.secret = pyotp.random_base32()
        encrypted_secret, key_version = encrypt_totp_secret(
            self.secret,
            self.user.pk,
        )
        self.device = TotpDevice.objects.create(
            user=self.user,
            encrypted_secret=encrypted_secret,
            key_version=key_version,
            confirmed_at=timezone.now(),
        )

    def test_totp_time_step_can_only_be_accepted_once(self):
        token = pyotp.TOTP(self.secret).now()

        self.assertTrue(verify_lawyer_factor(self.user, token))
        self.device.refresh_from_db()
        accepted_counter = self.device.last_accepted_timestep
        self.assertIsNotNone(accepted_counter)
        self.assertFalse(verify_lawyer_factor(self.user, token))
        self.assertEqual(
            TotpDevice.objects.get(pk=self.device.pk).last_accepted_timestep,
            accepted_counter,
        )

    def test_encryption_uses_fresh_nonces_and_authenticates_the_payload(self):
        first_ciphertext, first_version = encrypt_totp_secret(
            self.secret,
            self.user.pk,
        )
        second_ciphertext, second_version = encrypt_totp_secret(
            self.secret,
            self.user.pk,
        )

        self.assertEqual(first_version, second_version)
        self.assertNotEqual(first_ciphertext, second_ciphertext)
        self.assertEqual(
            decrypt_totp_secret(first_ciphertext, self.user.pk, first_version),
            self.secret,
        )
        tampered = first_ciphertext[:-2] + (
            "A" if first_ciphertext[-2] != "A" else "B"
        ) + first_ciphertext[-1]
        with self.assertRaises(ImproperlyConfigured):
            decrypt_totp_secret(tampered, self.user.pk, first_version)

    def test_totp_window_accepts_adjacent_step_but_rejects_expired_step(self):
        now = datetime(2025, 1, 1, 0, 1, tzinfo=datetime_timezone.utc)
        totp = pyotp.TOTP(self.secret)
        current_counter = totp.timecode(now)

        self.assertEqual(
            matching_totp_counter(
                self.secret,
                totp.at(now - timedelta(seconds=30)),
                now=now,
            ),
            current_counter - 1,
        )
        self.assertEqual(
            matching_totp_counter(
                self.secret,
                totp.at(now + timedelta(seconds=30)),
                now=now,
            ),
            current_counter + 1,
        )
        self.assertIsNone(
            matching_totp_counter(
                self.secret,
                totp.at(now - timedelta(seconds=60)),
                now=now,
            )
        )


@override_settings(DEBUG=True, TOTP_ENCRYPTION_KEY=TEST_KEY)
class OtpRateLimitTests(TestCase):
    def test_expired_ip_throttle_records_are_pruned(self):
        expired = OTPRequestAttempt.objects.create(ip_hash="a" * 64)
        OTPRequestAttempt.objects.filter(pk=expired.pk).update(
            created_at=timezone.now() - timedelta(minutes=16)
        )

        request_client_otp(
            "09121234614",
            requester_ip="198.51.100.15",
        )

        self.assertFalse(OTPRequestAttempt.objects.filter(pk=expired.pk).exists())

    def test_otp_requests_are_limited_per_ip(self):
        with patch("apps.accounts.services.OTP_IP_REQUEST_LIMIT", 2):
            request_client_otp("09121234602", requester_ip="198.51.100.10")
            request_client_otp("09121234603", requester_ip="198.51.100.10")

            with self.assertRaises(RateLimitExceeded):
                request_client_otp(
                    "09121234604",
                    requester_ip="198.51.100.10",
                )

        self.assertEqual(OTPRequestAttempt.objects.count(), 2)

    def test_otp_requests_are_limited_globally(self):
        with patch("apps.accounts.services.OTP_GLOBAL_REQUEST_LIMIT", 2):
            request_client_otp("09121234605", requester_ip="198.51.100.11")
            request_client_otp("09121234606", requester_ip="198.51.100.12")

            with self.assertRaises(RateLimitExceeded):
                request_client_otp(
                    "09121234607",
                    requester_ip="198.51.100.13",
                )

        self.assertEqual(OTPChallenge.objects.count(), 2)

    @override_settings(
        DEBUG=False,
        OTP_DELIVERY_BACKEND=(
            "apps.accounts.tests.test_security_controls.FailingDeliveryBackend"
        ),
    )
    def test_failed_production_delivery_consumes_the_undelivered_challenge(self):
        with self.assertRaises(OTPDeliveryUnavailable):
            request_client_otp(
                "09121234608",
                requester_ip="198.51.100.14",
            )

        challenge = OTPChallenge.objects.get(mobile="09121234608")
        self.assertIsNotNone(challenge.consumed_at)


@override_settings(
    TRUSTED_PROXY_NETWORKS=(ipaddress.ip_network("10.0.0.0/8"),),
)
class TrustedProxyTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_untrusted_forwarded_address_is_ignored(self):
        request = self.factory.get(
            "/Account/Login",
            REMOTE_ADDR="198.51.100.20",
            HTTP_X_FORWARDED_FOR="203.0.113.50",
        )

        self.assertEqual(get_client_ip(request), "198.51.100.20")

    def test_forwarded_chain_is_walked_from_trusted_proxy_inward(self):
        request = self.factory.get(
            "/Account/Login",
            REMOTE_ADDR="10.0.0.4",
            HTTP_X_FORWARDED_FOR="203.0.113.50, 10.0.0.3",
        )

        self.assertEqual(get_client_ip(request), "203.0.113.50")

    def test_invalid_forwarded_chain_falls_back_to_proxy_peer(self):
        request = self.factory.get(
            "/Account/Login",
            REMOTE_ADDR="10.0.0.4",
            HTTP_X_FORWARDED_FOR="203.0.113.50, forged",
        )

        self.assertEqual(get_client_ip(request), "10.0.0.4")

    def test_untrusted_forwarded_proto_is_removed_before_security_middleware(self):
        request = self.factory.get(
            "/",
            REMOTE_ADDR="198.51.100.20",
            HTTP_X_FORWARDED_PROTO="https",
        )
        observed = {}

        def downstream(current_request):
            observed.update(current_request.META)
            return HttpResponse()

        response = TrustedProxyHeadersMiddleware(downstream)(request)

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("HTTP_X_FORWARDED_PROTO", observed)

    def test_trusted_proxy_forwarded_proto_is_preserved(self):
        request = self.factory.get(
            "/",
            REMOTE_ADDR="10.0.0.4",
            HTTP_X_FORWARDED_PROTO="https",
        )
        observed = {}

        def downstream(current_request):
            observed.update(current_request.META)
            return HttpResponse()

        TrustedProxyHeadersMiddleware(downstream)(request)

        self.assertEqual(observed["HTTP_X_FORWARDED_PROTO"], "https")


@override_settings(
    TOTP_ENCRYPTION_KEYS=TEST_KEYRING,
    TOTP_ACTIVE_KEY_VERSION="2",
    TOTP_ENCRYPTION_KEY="",
)
class TotpKeyRotationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            mobile="09121234609",
            password="Secure-test-Password-837!",
        )
        self.secret = pyotp.random_base32()
        encrypted_secret, version = encrypt_totp_secret(
            self.secret,
            self.user.pk,
            key_version="1",
        )
        self.device = TotpDevice.objects.create(
            user=self.user,
            encrypted_secret=encrypted_secret,
            key_version=version,
            confirmed_at=timezone.now(),
        )

    def test_rotation_requires_operator_backup_attestation(self):
        with self.assertRaises(CommandError):
            call_command("rotate_totp_key")

        self.device.refresh_from_db()
        self.assertEqual(self.device.key_version, "1")
        self.assertEqual(
            decrypt_totp_secret(
                self.device.encrypted_secret,
                self.user.pk,
                "1",
            ),
            self.secret,
        )

    def test_unavailable_active_key_version_fails_closed(self):
        with override_settings(TOTP_ACTIVE_KEY_VERSION="missing"):
            with self.assertRaises(ImproperlyConfigured):
                active_key_version()

    def test_key_versions_cannot_alias_the_same_key_material(self):
        duplicated_keyring = json.dumps({"1": TEST_KEY, "2": TEST_KEY})
        with override_settings(
            TOTP_ENCRYPTION_KEYS=duplicated_keyring,
            TOTP_ACTIVE_KEY_VERSION="1",
        ):
            with self.assertRaises(ImproperlyConfigured):
                active_key_version()

    def test_totp_key_must_not_reuse_django_secret_key_material(self):
        with self.assertRaises(ImproperlyConfigured) as error:
            validate_keyring(
                keyring="",
                legacy_key=TEST_KEY,
                active_version="1",
                django_secret_key=TEST_KEY,
            )
        self.assertNotIn(TEST_KEY, str(error.exception))

    def test_production_startup_rejects_reused_key_without_disclosing_it(self):
        environment = os.environ.copy()
        environment.update(
            {
                "DJANGO_SETTINGS_MODULE": "config.settings.production",
                "DJANGO_SECRET_KEY": TEST_KEY,
                "DJANGO_ALLOWED_HOSTS": "lawyer.example.test",
                "TOTP_ENCRYPTION_KEY": TEST_KEY,
                "TOTP_ENCRYPTION_KEYS": "",
                "TOTP_ACTIVE_KEY_VERSION": "1",
                "DJANGO_TRUST_PROXY_HEADERS": "0",
                "OTP_TRUSTED_PROXY_IPS": "",
                "DATABASE_PATH": str(
                    Path(__file__).resolve().parents[3]
                    / "var"
                    / "db"
                    / "unused_key_reuse_test.sqlite3"
                ),
            }
        )
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import config.settings.production",
            ],
            cwd=Path(__file__).resolve().parents[3],
            env=environment,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "TOTP encryption keys must be independent from DJANGO_SECRET_KEY",
            result.stderr,
        )
        self.assertNotIn(TEST_KEY, result.stdout + result.stderr)

    def test_rotation_reencrypts_and_verifies_without_removing_old_key(self):
        output = StringIO()

        call_command(
            "rotate_totp_key",
            backup_verified=True,
            stdout=output,
        )

        self.device.refresh_from_db()
        self.assertEqual(self.device.key_version, "2")
        self.assertEqual(
            decrypt_totp_secret(
                self.device.encrypted_secret,
                self.user.pk,
                self.device.key_version,
            ),
            self.secret,
        )
        self.assertIn("rotated 1", output.getvalue())
        self.assertNotIn(self.secret, output.getvalue())

    def test_rotation_fails_closed_and_preserves_rows_when_old_data_is_invalid(self):
        self.device.encrypted_secret = "invalid-ciphertext"
        self.device.save(update_fields=("encrypted_secret",))

        with self.assertRaises(ImproperlyConfigured):
            call_command("rotate_totp_key", backup_verified=True)

        self.device.refresh_from_db()
        self.assertEqual(self.device.key_version, "1")
        self.assertEqual(self.device.encrypted_secret, "invalid-ciphertext")

    def test_mid_rotation_failure_rolls_back_every_device(self):
        second_user = User.objects.create_user(mobile="09121234616")
        second_secret = pyotp.random_base32()
        second_ciphertext, second_version = encrypt_totp_secret(
            second_secret,
            second_user.pk,
            key_version="1",
        )
        second_device = TotpDevice.objects.create(
            user=second_user,
            encrypted_secret=second_ciphertext,
            key_version=second_version,
            confirmed_at=timezone.now(),
        )
        before = {
            device.pk: (device.encrypted_secret, device.key_version)
            for device in (self.device, second_device)
        }

        from apps.accounts.management.commands import rotate_totp_key

        real_encrypt = rotate_totp_key.encrypt_totp_secret
        encryptions = 0

        def fail_on_second_encryption(*args, **kwargs):
            nonlocal encryptions
            encryptions += 1
            if encryptions == 2:
                raise ImproperlyConfigured("Injected rotation failure.")
            return real_encrypt(*args, **kwargs)

        with patch(
            "apps.accounts.management.commands.rotate_totp_key.encrypt_totp_secret",
            side_effect=fail_on_second_encryption,
        ):
            with self.assertRaises(ImproperlyConfigured):
                call_command("rotate_totp_key", backup_verified=True)

        self.assertEqual(encryptions, 2)
        for device in TotpDevice.objects.filter(pk__in=before):
            self.assertEqual(
                (device.encrypted_secret, device.key_version),
                before[device.pk],
            )


@override_settings(DEBUG=True, TOTP_ENCRYPTION_KEY=TEST_KEY)
class AdminLoginRateLimitTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            mobile="09121234615",
            password="Secure-test-Password-837!",
        )
        self.secret = pyotp.random_base32()
        encrypted_secret, key_version = encrypt_totp_secret(
            self.secret,
            self.user.pk,
        )
        TotpDevice.objects.create(
            user=self.user,
            encrypted_secret=encrypted_secret,
            key_version=key_version,
            confirmed_at=timezone.now(),
        )
        self.client = Client()

    def test_admin_login_failures_share_the_account_lockout(self):
        for _ in range(LOGIN_FAILURE_LIMIT):
            response = self.client.post(
                reverse("admin:login"),
                {"username": self.user.mobile, "password": "wrong-password"},
            )
            self.assertNotEqual(response.status_code, 429)

        self.assertEqual(
            LoginAttempt.objects.filter(
                mobile=self.user.mobile,
                succeeded=False,
            ).count(),
            LOGIN_FAILURE_LIMIT,
        )
        response = self.client.post(
            reverse("admin:login"),
            {"username": self.user.mobile, "password": "wrong-password"},
        )
        self.assertEqual(response.status_code, 429)

    def test_admin_password_success_still_requires_lawyer_mfa(self):
        for _ in range(3):
            self.client.post(
                reverse("admin:login"),
                {"username": self.user.mobile, "password": "wrong-password"},
            )

        response = self.client.post(
            reverse("admin:login"),
            {
                "username": self.user.mobile,
                "password": "Secure-test-Password-837!",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)
        self.assertNotIn("lawyer_mfa_user_id", self.client.session)
        self.assertEqual(
            LoginAttempt.objects.filter(
                mobile=self.user.mobile,
                succeeded=False,
            ).count(),
            3,
        )

        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(reverse("lawyer_login")))

        response = self.client.post(
            reverse("lawyer_login"),
            {"token": pyotp.TOTP(self.secret).now()},
        )
        self.assertRedirects(
            response,
            reverse("security_settings"),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            LoginAttempt.objects.filter(
                mobile=self.user.mobile,
                succeeded=False,
            ).count(),
            0,
        )
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 200)

    def test_lawyer_login_failures_lock_and_mfa_success_resets_the_counter(self):
        for _ in range(3):
            response = self.client.post(
                reverse("lawyer_login"),
                {
                    "mobile": self.user.mobile,
                    "password": "wrong-password",
                },
            )
            self.assertEqual(response.status_code, 200)

        response = self.client.post(
            reverse("lawyer_login"),
            {
                "mobile": self.user.mobile,
                "password": "Secure-test-Password-837!",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "کد تأیید یا کد بازیابی")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(
            LoginAttempt.objects.filter(
                mobile=self.user.mobile,
                succeeded=False,
            ).count(),
            3,
        )

        response = self.client.post(
            reverse("lawyer_login"),
            {"token": pyotp.TOTP(self.secret).now()},
        )
        self.assertRedirects(
            response,
            reverse("security_settings"),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            LoginAttempt.objects.filter(
                mobile=self.user.mobile,
                succeeded=False,
            ).count(),
            0,
        )

    def test_lawyer_login_is_locked_after_the_failure_limit(self):
        for _ in range(LOGIN_FAILURE_LIMIT):
            self.client.post(
                reverse("lawyer_login"),
                {
                    "mobile": self.user.mobile,
                    "password": "wrong-password",
                },
            )

        response = self.client.post(
            reverse("lawyer_login"),
            {
                "mobile": self.user.mobile,
                "password": "Secure-test-Password-837!",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "تلاش‌های ورود بیش از حد مجاز است.")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(
            LoginAttempt.objects.filter(
                mobile=self.user.mobile,
                succeeded=False,
            ).count(),
            LOGIN_FAILURE_LIMIT,
        )


@override_settings(DEBUG=True, TOTP_ENCRYPTION_KEY=TEST_KEY)
class AtomicCredentialConsumptionTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            mobile="09121234610",
            password="Secure-test-Password-837!",
        )
        self.secret = pyotp.random_base32()
        encrypted_secret, key_version = encrypt_totp_secret(
            self.secret,
            self.user.pk,
        )
        self.device = TotpDevice.objects.create(
            user=self.user,
            encrypted_secret=encrypted_secret,
            key_version=key_version,
            confirmed_at=timezone.now(),
        )

    def _run_in_worker_connection(self, callback):
        close_old_connections()
        try:
            return callback()
        finally:
            close_old_connections()

    def test_concurrent_totp_replay_has_exactly_one_success(self):
        token = pyotp.TOTP(self.secret).now()
        barrier = Barrier(2)
        from apps.accounts import services

        real_match = services.matching_totp_counter

        def synchronized_match(*args, **kwargs):
            counter = real_match(*args, **kwargs)
            barrier.wait(timeout=10)
            return counter

        with (
            patch(
                "apps.accounts.services.matching_totp_counter",
                side_effect=synchronized_match,
            ),
            ThreadPoolExecutor(max_workers=2) as executor,
        ):
            futures = [
                executor.submit(
                    self._run_in_worker_connection,
                    lambda: verify_lawyer_factor(self.user, token),
                )
                for _ in range(2)
            ]
            results = [future.result(timeout=20) for future in futures]

        self.assertEqual(results.count(True), 1)

    def test_concurrent_recovery_code_replay_has_exactly_one_success(self):
        recovery_code = replace_recovery_codes(self.user)[0]
        barrier = Barrier(2)
        from apps.accounts import services

        real_check = services.check_password

        def synchronized_check(raw_password, encoded, *args, **kwargs):
            if raw_password == recovery_code:
                barrier.wait(timeout=10)
            return real_check(raw_password, encoded, *args, **kwargs)

        with (
            patch(
                "apps.accounts.services.check_password",
                side_effect=synchronized_check,
            ),
            ThreadPoolExecutor(max_workers=2) as executor,
        ):
            futures = [
                executor.submit(
                    self._run_in_worker_connection,
                    lambda: verify_lawyer_factor(self.user, recovery_code),
                )
                for _ in range(2)
            ]
            results = [future.result(timeout=20) for future in futures]

        self.assertEqual(results.count(True), 1)
        self.assertEqual(
            RecoveryCode.objects.filter(
                user=self.user,
                used_at__isnull=False,
            ).count(),
            1,
        )

    def test_concurrent_otp_replay_creates_one_client(self):
        mobile = "09121234611"
        code = request_client_otp(mobile, requester_ip="198.51.100.21")
        barrier = Barrier(2)

        def verify():
            barrier.wait(timeout=10)
            return authenticate_client_otp(
                mobile,
                code,
                full_name="موکل آزمایشی",
            )

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(self._run_in_worker_connection, verify)
                for _ in range(2)
            ]
            results = [future.result(timeout=20) for future in futures]

        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(User.objects.filter(mobile=mobile).count(), 1)

    def test_concurrent_otp_requests_cannot_exceed_ip_limit(self):
        barrier = Barrier(2)

        def request(mobile):
            barrier.wait(timeout=10)
            try:
                return request_client_otp(
                    mobile,
                    requester_ip="198.51.100.22",
                )
            except RateLimitExceeded:
                return None

        with (
            patch("apps.accounts.services.OTP_IP_REQUEST_LIMIT", 1),
            ThreadPoolExecutor(max_workers=2) as executor,
        ):
            futures = [
                executor.submit(
                    self._run_in_worker_connection,
                    lambda mobile=mobile: request(mobile),
                )
                for mobile in ("09121234612", "09121234613")
            ]
            results = [future.result(timeout=20) for future in futures]

        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(OTPChallenge.objects.count(), 1)

    def test_concurrent_otp_requests_cannot_exceed_global_limit(self):
        barrier = Barrier(2)

        with patch("apps.accounts.services.OTP_GLOBAL_REQUEST_LIMIT", 3):
            request_client_otp("09121234620", requester_ip="198.51.100.30")
            request_client_otp("09121234621", requester_ip="198.51.100.31")

            def request(mobile, requester_ip):
                barrier.wait(timeout=10)
                try:
                    return request_client_otp(mobile, requester_ip=requester_ip)
                except RateLimitExceeded:
                    return None

            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = [
                    executor.submit(
                        self._run_in_worker_connection,
                        lambda mobile=mobile, ip=ip: request(mobile, ip),
                    )
                    for mobile, ip in (
                        ("09121234622", "198.51.100.32"),
                        ("09121234623", "198.51.100.33"),
                    )
                ]
                results = [future.result(timeout=20) for future in futures]

        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(OTPChallenge.objects.count(), 3)

    def test_concurrent_otp_requests_cannot_exceed_mobile_limit(self):
        mobile = "09121234624"
        barrier = Barrier(2)

        with patch("apps.accounts.services.OTP_REQUEST_LIMIT", 3):
            request_client_otp(mobile, requester_ip="198.51.100.34")
            request_client_otp(mobile, requester_ip="198.51.100.35")

            def request(requester_ip):
                barrier.wait(timeout=10)
                try:
                    return request_client_otp(mobile, requester_ip=requester_ip)
                except RateLimitExceeded:
                    return None

            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = [
                    executor.submit(
                        self._run_in_worker_connection,
                        lambda ip=ip: request(ip),
                    )
                    for ip in ("198.51.100.36", "198.51.100.37")
                ]
                results = [future.result(timeout=20) for future in futures]

        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(OTPChallenge.objects.filter(mobile=mobile).count(), 3)

    def test_concurrent_failed_login_attempts_stop_at_the_lockout_limit(self):
        worker_count = LOGIN_FAILURE_LIMIT + 3
        barrier = Barrier(worker_count)

        def attempt():
            barrier.wait(timeout=10)
            return run_login_attempt(self.user.mobile, lambda: False)

        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            futures = [
                executor.submit(self._run_in_worker_connection, attempt)
                for _ in range(worker_count)
            ]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(sum(allowed for allowed, _ in results), LOGIN_FAILURE_LIMIT)
        self.assertEqual(
            LoginAttempt.objects.filter(
                mobile=self.user.mobile,
                succeeded=False,
            ).count(),
            LOGIN_FAILURE_LIMIT,
        )

    def test_concurrent_login_attempts_at_lockout_threshold_allow_only_one(self):
        for _ in range(LOGIN_FAILURE_LIMIT - 1):
            LoginAttempt.objects.create(
                mobile=self.user.mobile,
                succeeded=False,
            )
        barrier = Barrier(3)

        def attempt():
            barrier.wait(timeout=10)
            return run_login_attempt(self.user.mobile, lambda: False)

        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = [
                executor.submit(self._run_in_worker_connection, attempt)
                for _ in range(3)
            ]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(sum(allowed for allowed, _ in results), 1)
        self.assertEqual(
            LoginAttempt.objects.filter(
                mobile=self.user.mobile,
                succeeded=False,
            ).count(),
            LOGIN_FAILURE_LIMIT,
        )

    def test_login_verification_error_rolls_back_reservation_and_can_retry(self):
        def fail_verification():
            raise RuntimeError("verification failed")

        with self.assertRaisesRegex(RuntimeError, "verification failed"):
            run_login_attempt(self.user.mobile, fail_verification)

        self.assertFalse(LoginAttempt.objects.filter(mobile=self.user.mobile).exists())
        self.assertEqual(
            run_login_attempt(self.user.mobile, lambda: False),
            (True, False),
        )

    def test_concurrent_otp_failures_cannot_cross_the_login_lockout_boundary(self):
        mobile = "09121234625"
        request_client_otp(mobile, requester_ip="198.51.100.38")
        request_client_otp(mobile, requester_ip="198.51.100.39")
        LoginAttempt.objects.bulk_create(
            [
                LoginAttempt(mobile=mobile, succeeded=False)
                for _ in range(LOGIN_FAILURE_LIMIT - 1)
            ]
        )
        barrier = Barrier(2)

        def attempt():
            barrier.wait(timeout=10)
            return authenticate_client_otp(
                mobile,
                "invalid-code",
                full_name="موکل آزمایشی",
            )

        with (
            patch("apps.accounts.services.check_password", return_value=False),
            ThreadPoolExecutor(max_workers=2) as executor,
        ):
            futures = [
                executor.submit(self._run_in_worker_connection, attempt)
                for _ in range(2)
            ]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(results, [None, None])
        self.assertEqual(
            LoginAttempt.objects.filter(
                mobile=mobile,
                succeeded=False,
            ).count(),
            LOGIN_FAILURE_LIMIT,
        )

    def test_otp_failure_transaction_rolls_back_and_can_retry(self):
        mobile = "09121234626"
        request_client_otp(mobile, requester_ip="198.51.100.40")
        challenge = OTPChallenge.objects.get(mobile=mobile)
        real_create = LoginAttempt.objects.create

        def fail_failure_record(*args, **kwargs):
            if kwargs.get("succeeded") is False:
                raise RuntimeError("failure record unavailable")
            return real_create(*args, **kwargs)

        with (
            patch(
                "apps.accounts.services.LoginAttempt.objects.create",
                side_effect=fail_failure_record,
            ),
            self.assertRaisesRegex(RuntimeError, "failure record unavailable"),
        ):
            authenticate_client_otp(
                mobile,
                "invalid-code",
                full_name="موکل آزمایشی",
            )

        challenge.refresh_from_db()
        self.assertEqual(challenge.attempts, 0)
        self.assertIsNone(challenge.consumed_at)
        self.assertFalse(
            LoginAttempt.objects.filter(
                mobile=mobile,
                succeeded=False,
            ).exists()
        )

        self.assertIsNone(
            authenticate_client_otp(
                mobile,
                "invalid-code",
                full_name="موکل آزمایشی",
            )
        )
        challenge.refresh_from_db()
        self.assertEqual(challenge.attempts, 1)
        self.assertEqual(
            LoginAttempt.objects.filter(
                mobile=mobile,
                succeeded=False,
            ).count(),
            1,
        )
