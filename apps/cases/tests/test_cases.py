from datetime import date

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.selectors import (
    get_authenticated_client_identity,
    get_authenticated_lawyer_identity,
)
from apps.cases.forms import JalaliDateField
from apps.cases.models import (
    Case,
    CaseAuditEvent,
    CaseListValue,
    CaseStatusHistory,
)
from apps.cases.services import (
    add_case_note,
    close_case,
    create_case,
    get_case_for_client,
    update_case,
)
from apps.clients.models import ClientProfile
from apps.clients.services import resolve_case_client_profile


class CaseServiceTests(TestCase):
    def setUp(self):
        self.lawyer = User.objects.create_superuser(
            mobile="09121111111",
            password="Secure-test-Password-837!",
        )
        self.client_a = User.objects.create_user(mobile="09122222222")
        self.client_b = User.objects.create_user(mobile="09123333333")
        self.profile_a = ClientProfile.objects.create(
            user=self.client_a,
            full_name="موکل یک",
        )
        self.profile_b = ClientProfile.objects.create(
            user=self.client_b,
            full_name="موکل دو",
        )
        self.lawyer_identity = get_authenticated_lawyer_identity(self.lawyer)
        self.client_identity_a = get_authenticated_client_identity(self.client_a)
        self.client_identity_b = get_authenticated_client_identity(self.client_b)
        self.case_type = CaseListValue.objects.create(
            kind=CaseListValue.Kind.TYPE,
            label="حقوقی",
        )
        self.stage = CaseListValue.objects.create(
            kind=CaseListValue.Kind.STAGE,
            label="بدوی",
        )
        self.outcome = CaseListValue.objects.create(
            kind=CaseListValue.Kind.OUTCOME,
            label="مختومه",
        )

    def create_case(self, profile=None):
        profile = profile or self.profile_a
        reference = resolve_case_client_profile(
            profile.pk,
            identity=self.lawyer_identity,
        )
        return create_case(
            identity=self.lawyer_identity,
            client_profile_reference=reference,
            title="پروندهٔ آزمایشی",
            case_type_id=self.case_type.pk,
            stage_id=self.stage.pk,
            opened_on=date(2025, 3, 21),
        )

    def test_create_case_uses_issued_client_profile_reference_and_audits_creation(self):
        case = self.create_case()

        self.assertEqual(case.client_profile_id, self.profile_a.pk)
        self.assertFalse(hasattr(case, "responsible_lawyer_id"))
        self.assertEqual(CaseStatusHistory.objects.get(case=case).new_status, "active")
        audit = CaseAuditEvent.objects.get(case=case)
        self.assertEqual(audit.action, "created")
        self.assertIn("client_profile", audit.changed_fields)

    def test_case_creation_rejects_raw_profile_id_and_invalid_list_category(self):
        with self.assertRaises(PermissionDenied):
            create_case(
                identity=self.lawyer_identity,
                client_profile_reference=self.profile_b.pk,
                title="پرونده",
                case_type_id=self.case_type.pk,
                stage_id=self.stage.pk,
                opened_on=date(2025, 3, 21),
            )

        wrong_kind = CaseListValue.objects.create(
            kind=CaseListValue.Kind.STAGE,
            label="مرحلهٔ دیگر",
        )
        reference = resolve_case_client_profile(
            self.profile_a.pk,
            identity=self.lawyer_identity,
        )
        with self.assertRaises(ValidationError):
            create_case(
                identity=self.lawyer_identity,
                client_profile_reference=reference,
                title="پرونده",
                case_type_id=wrong_kind.pk,
                stage_id=self.stage.pk,
                opened_on=date(2025, 3, 21),
            )

    def test_client_case_selector_cannot_read_another_profiles_case(self):
        case_a = self.create_case(self.profile_a)
        case_b = self.create_case(self.profile_b)

        self.assertEqual(
            get_case_for_client(
                identity=self.client_identity_a,
                case_id=case_a.pk,
            ).pk,
            case_a.pk,
        )
        with self.assertRaises(Case.DoesNotExist):
            get_case_for_client(
                identity=self.client_identity_a,
                case_id=case_b.pk,
            )

    def test_case_updates_reject_profile_reassignment_and_record_status_history(self):
        case = self.create_case()
        with self.assertRaises(ValidationError):
            update_case(
                identity=self.lawyer_identity,
                case_id=case.pk,
                values={"client_profile_id": self.profile_b.pk},
            )

        close_case(
            identity=self.lawyer_identity,
            case_id=case.pk,
            closed_on=date(2025, 4, 1),
            outcome_id=self.outcome.pk,
        )
        self.assertEqual(
            CaseStatusHistory.objects.filter(case=case).count(),
            2,
        )
        self.assertEqual(CaseAuditEvent.objects.filter(case=case).count(), 2)

    def test_case_clean_requires_close_date_and_outcome(self):
        case = self.create_case()
        case.status = Case.Status.CLOSED
        with self.assertRaises(ValidationError):
            case.full_clean()

    def test_jalali_date_field_accepts_persian_digits_and_returns_gregorian_date(self):
        field = JalaliDateField()

        self.assertEqual(
            field.clean("۱۴۰۴/۰۱/۰۱"),
            date(2025, 3, 21),
        )


class CaseViewPrivacyTests(TestCase):
    def setUp(self):
        self.lawyer = User.objects.create_superuser(
            mobile="09124444444",
            password="Secure-test-Password-837!",
        )
        self.client_user = User.objects.create_user(mobile="09125555555")
        self.profile = ClientProfile.objects.create(
            user=self.client_user,
            full_name="موکل",
        )
        self.case_type = CaseListValue.objects.create(
            kind=CaseListValue.Kind.TYPE,
            label="حقوقی",
        )
        self.stage = CaseListValue.objects.create(
            kind=CaseListValue.Kind.STAGE,
            label="بدوی",
        )
        identity = get_authenticated_lawyer_identity(self.lawyer)
        reference = resolve_case_client_profile(self.profile.pk, identity=identity)
        self.case = create_case(
            identity=identity,
            client_profile_reference=reference,
            title="پروندهٔ موکل",
            case_type_id=self.case_type.pk,
            stage_id=self.stage.pk,
            opened_on=date(2025, 3, 21),
            short_note="یادداشت محرمانهٔ وکیل",
        )
        add_case_note(
            identity=identity,
            case_id=self.case.pk,
            body="متن محرمانهٔ یادداشت داخلی",
        )
        self.client = Client()

    def test_client_case_detail_does_not_render_lawyer_note_or_internal_fields(self):
        self.client.force_login(self.client_user)

        response = self.client.get(
            reverse("cases_client:case_detail", kwargs={"case_id": self.case.pk})
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.case.title)
        self.assertNotContains(response, "یادداشت محرمانهٔ وکیل")
        self.assertNotContains(response, "متن محرمانهٔ یادداشت داخلی")
        self.assertNotContains(response, "شعبه")

    def test_client_cannot_open_another_case_by_guessing_its_uuid(self):
        other_user = User.objects.create_user(mobile="09126666666")
        other_profile = ClientProfile.objects.create(
            user=other_user,
            full_name="موکل دیگر",
        )
        identity = get_authenticated_lawyer_identity(self.lawyer)
        reference = resolve_case_client_profile(other_profile.pk, identity=identity)
        other_case = create_case(
            identity=identity,
            client_profile_reference=reference,
            title="پروندهٔ دیگر",
            case_type_id=self.case_type.pk,
            stage_id=self.stage.pk,
            opened_on=date(2025, 3, 21),
        )
        self.client.force_login(self.client_user)

        response = self.client.get(
            reverse(
                "cases_client:case_detail",
                kwargs={"case_id": other_case.pk},
            )
        )

        self.assertEqual(response.status_code, 404)
