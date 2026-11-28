import base64
from io import StringIO
from datetime import timedelta
from unittest.mock import patch

import pyotp
from django.contrib.auth.hashers import check_password
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import (
    LoginAttempt,
    OTPChallenge,
    RecoveryCode,
    TotpDevice,
    User,
)
from apps.accounts.phone import normalize_mobile
from apps.accounts.security import (
    decrypt_totp_secret,
    encrypt_totp_secret,
)
from apps.accounts.services import (
    OTPDeliveryUnavailable,
    RateLimitExceeded,
    authenticate_client_otp,
    is_login_locked,
    replace_recovery_codes,
    request_client_otp,
    verify_lawyer_factor,
)
from apps.clients.models import ClientProfile

TEST_KEY = base64.urlsafe_b64encode(bytes(range(32))).decode("ascii")


@override_settings(DEBUG=True, TOTP_ENCRYPTION_KEY=TEST_KEY)
class PhoneAndOtpTests(TestCase):
    def test_mobile_normalizes_persian_digits_and_iran_country_prefix(self):
        self.assertEqual(normalize_mobile("+۹۸ (۹۱۲) ۱۲۳-۴۵۶۷"), "09121234567")
        self.assertEqual(normalize_mobile("٠٠٩٨٩١٢١٢٣٤٥٦٧"), "09121234567")

    def test_otp_is_hashed_expires_and_cannot_be_replayed(self):
        mobile = "09121234567"
        code = request_client_otp(mobile)
        challenge = OTPChallenge.objects.get(mobile=mobile)
        LoginAttempt.objects.create(mobile=mobile, succeeded=False)

        self.assertNotEqual(challenge.code_hash, code)
        self.assertTrue(check_password(code, challenge.code_hash))

        user = authenticate_client_otp(
            mobile,
            code,
            full_name="موکل آزمایشی",
            contact_email="client@example.test",
        )
        self.assertEqual(user.role, User.Role.CLIENT)
        self.assertIsNone(authenticate_client_otp(mobile, code, full_name=""))
        self.assertTrue(OTPChallenge.objects.get(pk=challenge.pk).consumed_at)
        profile = ClientProfile.objects.get(user=user)
        self.assertEqual(profile.full_name, "موکل آزمایشی")
        self.assertEqual(profile.contact_email, "client@example.test")
        self.assertFalse(
            LoginAttempt.objects.filter(
                mobile=mobile,
                succeeded=False,
            ).exists()
        )

    def test_otp_cannot_be_used_after_expiry(self):
        mobile = "09121234568"
        code = request_client_otp(mobile)
        expired_at = timezone.now() + timedelta(minutes=6)

        result = authenticate_client_otp(
            mobile,
            code,
            full_name="موکل آزمایشی",
            now=expired_at,
        )

        self.assertIsNone(result)
        self.assertFalse(User.objects.filter(mobile=mobile).exists())

    def test_wrong_otp_attempts_lock_the_mobile_and_consume_challenge(self):
        mobile = "09121234569"
        with patch("apps.accounts.services.secrets.randbelow", return_value=12345):
            request_client_otp(mobile)

        for _ in range(5):
            authenticate_client_otp(mobile, "000000", full_name="موکل آزمایشی")

        challenge = OTPChallenge.objects.get(mobile=mobile)
        self.assertEqual(challenge.attempts, 5)
        self.assertIsNotNone(challenge.consumed_at)
        self.assertTrue(is_login_locked(mobile))
        self.assertEqual(LoginAttempt.objects.filter(mobile=mobile, succeeded=False).count(), 5)

    def test_otp_requests_are_rate_limited(self):
        mobile = "09121234570"
        for _ in range(3):
            request_client_otp(mobile)

        with self.assertRaises(RateLimitExceeded):
            request_client_otp(mobile)

    @override_settings(DEBUG=False, OTP_DELIVERY_BACKEND="")
    def test_production_does_not_issue_otp_without_delivery_backend(self):
        with self.assertRaises(OTPDeliveryUnavailable):
            request_client_otp("09121234571")
        self.assertEqual(OTPChallenge.objects.count(), 0)

    def test_pre_registered_profile_is_linked_without_overwriting_its_data(self):
        mobile = "09121234572"
        profile = ClientProfile.objects.create(
            full_name="نام ثبت‌شده",
            contact_email="registered@example.test",
            registration_mobile=mobile,
        )
        code = request_client_otp(mobile)

        user = authenticate_client_otp(
            mobile,
            code,
            full_name="نام ورودی",
            contact_email="submitted@example.test",
        )

        profile.refresh_from_db()
        self.assertEqual(profile.user_id, user.pk)
        self.assertIsNone(profile.registration_mobile)
        self.assertEqual(profile.full_name, "نام ثبت‌شده")
        self.assertEqual(profile.contact_email, "registered@example.test")

    def test_client_login_view_completes_otp_registration(self):
        mobile = "09121234575"
        response = self.client.post(
            reverse("client_login"),
            {"action": "request_otp", "mobile": mobile},
        )
        self.assertEqual(response.status_code, 200)
        code = response.context["debug_otp"]

        response = self.client.post(
            reverse("client_login"),
            {
                "action": "verify_otp",
                "code": code,
                "full_name": "موکل از مسیر وب",
                "contact_email": "web@example.test",
            },
        )

        self.assertRedirects(response, reverse("client_profile"))
        user = User.objects.get(mobile=mobile)
        self.assertEqual(ClientProfile.objects.get(user=user).full_name, "موکل از مسیر وب")
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))

    def test_logout_invalidates_client_session(self):
        mobile = "09121234576"
        user = User.objects.create_user(mobile=mobile)
        ClientProfile.objects.create(user=user, full_name="موکل خروج")
        self.client.force_login(user)

        response = self.client.post(reverse("logout"))

        self.assertRedirects(response, reverse("client_login"), fetch_redirect_response=False)
        response = self.client.get(reverse("client_profile"))
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)


@override_settings(TOTP_ENCRYPTION_KEY=TEST_KEY)
class LawyerMfaTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            mobile="09121234573",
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
        self.client = Client()

    def test_totp_secret_is_authenticated_and_bound_to_user(self):
        encrypted, key_version = encrypt_totp_secret(self.secret, self.user.pk)
        self.assertNotEqual(encrypted, self.secret)
        self.assertEqual(
            decrypt_totp_secret(encrypted, self.user.pk, key_version),
            self.secret,
        )
        with self.assertRaises(ImproperlyConfigured):
            decrypt_totp_secret(encrypted, "another-user", key_version)

    def test_lawyer_login_requires_password_then_totp(self):
        response = self.client.post(
            reverse("lawyer_login"),
            {
                "mobile": self.user.mobile,
                "password": "Secure-test-Password-837!",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "کد برنامهٔ تأیید هویت")
        self.assertNotIn("_auth_user_id", self.client.session)

        response = self.client.post(
            reverse("lawyer_login"),
            {"token": pyotp.TOTP(self.secret).now()},
        )
        self.assertRedirects(response, reverse("security_settings"), fetch_redirect_response=False)
        self.assertEqual(
            self.client.session["lawyer_mfa_user_id"],
            str(self.user.pk),
        )
        self.assertEqual(self.client.get(reverse("security_settings")).status_code, 200)

    def test_lawyer_panel_redirects_authenticated_sessions_without_mfa(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("security_settings"))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f"{reverse('lawyer_login')}?next=%2FPanel%2FSecurity")

    def test_recovery_code_is_single_use(self):
        codes = ["A-B_example"] + [f"recovery_{index}" for index in range(9)]
        with patch("apps.accounts.services.secrets.token_urlsafe", side_effect=codes):
            recovery_code = replace_recovery_codes(self.user)[0]

        self.assertTrue(verify_lawyer_factor(self.user, recovery_code))
        self.assertFalse(verify_lawyer_factor(self.user, recovery_code))
        self.assertTrue(
            RecoveryCode.objects.filter(user=self.user, used_at__isnull=False).exists()
        )

    def test_first_lawyer_login_requires_totp_setup(self):
        self.device.delete()
        response = self.client.post(
            reverse("lawyer_login"),
            {
                "mobile": self.user.mobile,
                "password": "Secure-test-Password-837!",
            },
        )
        self.assertRedirects(
            response,
            reverse("lawyer_totp_setup"),
            fetch_redirect_response=False,
        )

        response = self.client.get(reverse("lawyer_totp_setup"))
        secret = response.context["secret"]
        response = self.client.post(
            reverse("lawyer_totp_setup"),
            {"token": pyotp.TOTP(secret).now()},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "کدهای بازیابی")
        self.assertEqual(
            self.client.session["lawyer_mfa_user_id"],
            str(self.user.pk),
        )
        self.assertTrue(
            TotpDevice.objects.get(user=self.user).confirmed_at
        )

    def test_client_cannot_open_lawyer_security_settings(self):
        client_user = User.objects.create_user(mobile="09121234574")
        self.client.force_login(client_user)

        response = self.client.get(reverse("security_settings"))

        self.assertEqual(response.status_code, 403)

@override_settings(TOTP_ENCRYPTION_KEY=TEST_KEY)
class CreateLawyerCommandTests(TestCase):
    def test_create_lawyer_command_creates_account_without_printing_mobile(self):
        output = StringIO()
        password = "Secure-test-Password-837!"
        with (
            patch("builtins.input", return_value="09121234585"),
            patch("apps.accounts.management.commands.create_lawyer.getpass", return_value=password),
        ):
            call_command("create_lawyer", stdout=output)

        self.assertTrue(User.objects.filter(mobile="09121234585", role=User.Role.LAWYER).exists())
        self.assertNotIn("09121234585", output.getvalue())

    def test_database_rejects_a_second_lawyer(self):
        User.objects.create_superuser(
            mobile="09121234586",
            password="Secure-test-Password-837!",
        )
        second_lawyer = User(
            mobile="09121234587",
            password="Secure-test-Password-837!",
            role=User.Role.LAWYER,
            is_staff=True,
            is_superuser=True,
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.bulk_create([second_lawyer])

        self.assertEqual(User.objects.filter(role=User.Role.LAWYER).count(), 1)
