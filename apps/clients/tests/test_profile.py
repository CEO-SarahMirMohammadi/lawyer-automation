from django.core.exceptions import PermissionDenied
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.selectors import (
    ActiveClientIdentity,
    _issue_active_client_identity,
    get_authenticated_client_identity,
    get_authenticated_lawyer_identity,
)
from apps.clients.models import ClientProfile
from apps.clients.services import (
    CaseClientProfileReference,
    RegistrationProfileLinkUnavailable,
    create_client_profile,
    get_own_profile,
    link_registration_profile,
    resolve_case_client_profile,
    update_own_profile,
    validate_case_client_profile_reference,
)


class ClientProfileOwnershipTests(TestCase):
    def setUp(self):
        self.client_a = User.objects.create_user(mobile="09121234581")
        self.client_b = User.objects.create_user(mobile="09121234582")
        self.profile_a = ClientProfile.objects.create(
            user=self.client_a,
            full_name="موکل یک",
            contact_email="one@example.test",
        )
        self.profile_b = ClientProfile.objects.create(
            user=self.client_b,
            full_name="موکل دو",
            contact_email="two@example.test",
        )
        self.identity_a = _issue_active_client_identity(self.client_a)
        self.identity_b = _issue_active_client_identity(self.client_b)

    def test_profile_service_updates_only_authenticated_owners_profile(self):
        profile = get_own_profile(self.identity_a)
        self.assertEqual(profile.pk, self.profile_a.pk)
        self.assertEqual(get_own_profile(self.identity_b).pk, self.profile_b.pk)

        update_own_profile(
            self.identity_a,
            full_name="موکل یک ویرایش‌شده",
            contact_email="updated@example.test",
        )

        self.profile_a.refresh_from_db()
        self.profile_b.refresh_from_db()
        self.assertEqual(self.profile_a.full_name, "موکل یک ویرایش‌شده")
        self.assertEqual(self.profile_b.full_name, "موکل دو")
        self.assertEqual(self.profile_b.contact_email, "two@example.test")

    def test_unlinked_or_wrong_role_user_cannot_access_client_profile_service(self):
        unlinked_client = User.objects.create_user(mobile="09121234583")
        lawyer = User.objects.create_superuser(
            mobile="09121234584",
            password="Secure-test-Password-837!",
        )

        with self.assertRaises(PermissionDenied):
            get_own_profile(_issue_active_client_identity(unlinked_client))
        with self.assertRaises(PermissionDenied):
            get_own_profile(_issue_active_client_identity(lawyer))

    def test_inactive_or_unauthenticated_accounts_cannot_receive_identity_context(self):
        self.client_b.is_active = False
        self.client_b.save(update_fields=("is_active",))
        self.assertIsNone(get_authenticated_client_identity(self.client_b))
        self.assertIsNone(_issue_active_client_identity(self.client_b))
        self.assertIsNone(get_authenticated_client_identity(None))

    def test_profile_view_does_not_accept_another_users_id(self):
        client = Client()
        client.force_login(self.client_a)

        response = client.post(
            reverse("client_profile"),
            {
                "full_name": "موکل یک از طریق فرم",
                "contact_email": "form@example.test",
                "user": str(self.client_b.pk),
            },
        )

        self.assertRedirects(response, reverse("client_profile"), fetch_redirect_response=False)
        self.profile_a.refresh_from_db()
        self.profile_b.refresh_from_db()
        self.assertEqual(self.profile_a.full_name, "موکل یک از طریق فرم")
        self.assertEqual(self.profile_b.full_name, "موکل دو")

    def test_clients_identity_context_cannot_be_forged_by_callers(self):
        with self.assertRaises(TypeError):
            ActiveClientIdentity(
                user_id=self.client_b.pk,
                mobile=self.client_b.mobile,
            )
        forged = object.__new__(ActiveClientIdentity)
        with self.assertRaises(PermissionDenied):
            create_client_profile(
                identity=forged,
                full_name="هویت جعلی",
            )

    def test_registration_link_requires_active_client_with_matching_mobile(self):
        registration_mobile = "09121234586"
        profile = ClientProfile.objects.create(
            full_name="موکل ثبت‌شده",
            registration_mobile=registration_mobile,
        )
        lawyer = User.objects.create_superuser(
            mobile="09121234587",
            password="Secure-test-Password-837!",
        )

        with self.assertRaises(PermissionDenied):
            link_registration_profile(profile.pk, identity=lawyer.pk)
        with self.assertRaises(RegistrationProfileLinkUnavailable):
            link_registration_profile(
                profile.pk,
                identity=self.identity_a,
            )
        with self.assertRaises(PermissionDenied):
            create_client_profile(
                identity=lawyer.pk,
                full_name="حساب نامعتبر",
            )

        profile.refresh_from_db()
        self.assertIsNone(profile.user_id)
        self.assertEqual(profile.registration_mobile, registration_mobile)

    def test_service_contract_does_not_accept_raw_user_ids(self):
        with self.assertRaises(TypeError):
            create_client_profile(
                user_id=self.client_b.pk,
                full_name="اتصال غیرمجاز",
            )
        with self.assertRaises(TypeError):
            link_registration_profile(
                self.profile_b.pk,
                user_id=self.client_a.pk,
            )

        self.profile_b.refresh_from_db()
        self.assertEqual(self.profile_b.user_id, self.client_b.pk)

    def test_registration_link_cannot_reassign_another_clients_profile(self):
        with self.assertRaises(RegistrationProfileLinkUnavailable):
            link_registration_profile(self.profile_b.pk, identity=self.identity_a)

        self.profile_b.refresh_from_db()
        self.assertEqual(self.profile_b.user_id, self.client_b.pk)

    def test_case_profile_reference_is_issued_to_active_lawyer_only(self):
        lawyer = User.objects.create_superuser(
            mobile="09121234589",
            password="Secure-test-Password-837!",
        )
        lawyer_identity = get_authenticated_lawyer_identity(lawyer)
        reference = resolve_case_client_profile(
            self.profile_a.pk,
            identity=lawyer_identity,
        )

        self.assertEqual(
            validate_case_client_profile_reference(
                reference,
                identity=lawyer_identity,
            ).profile_id,
            self.profile_a.pk,
        )
        with self.assertRaises(PermissionDenied):
            resolve_case_client_profile(
                self.profile_b.pk,
                identity=self.identity_a,
            )
        with self.assertRaises(TypeError):
            CaseClientProfileReference(profile_id=self.profile_b.pk)

    def test_case_profile_reference_is_revalidated_after_issue(self):
        lawyer = User.objects.create_superuser(
            mobile="09121234590",
            password="Secure-test-Password-837!",
        )
        identity = get_authenticated_lawyer_identity(lawyer)
        reference = resolve_case_client_profile(
            self.profile_a.pk,
            identity=identity,
        )
        lawyer.is_active = False
        lawyer.save(update_fields=("is_active",))

        with self.assertRaises(PermissionDenied):
            validate_case_client_profile_reference(
                reference,
                identity=identity,
            )
