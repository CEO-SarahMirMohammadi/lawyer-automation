from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import jdatetime
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.selectors import (
    get_authenticated_client_identity,
    get_authenticated_lawyer_identity,
)
from apps.cases.models import Case, CaseListValue
from apps.cases.services import create_case
from apps.clients.models import ClientProfile
from apps.clients.services import resolve_case_client_profile
from apps.deadlines.forms import DeadlineForm
from apps.deadlines.models import Deadline, DeadlineAuditEvent
from apps.deadlines.services import (
    create_deadline,
    get_deadline_for_lawyer,
    get_lawyer_dashboard,
    list_deadlines_for_lawyer,
    soft_delete_deadline,
    update_deadline,
)


class DeadlineTestDataMixin:
    def setUp(self):
        self.lawyer = User.objects.create_superuser(
            mobile="09127770101",
            password="Secure-test-Password-837!",
        )
        self.client_a = User.objects.create_user(mobile="09127770102")
        self.client_b = User.objects.create_user(mobile="09127770103")
        self.profile_a = ClientProfile.objects.create(
            user=self.client_a,
            full_name="موکل الف",
        )
        self.profile_b = ClientProfile.objects.create(
            user=self.client_b,
            full_name="موکل ب",
        )
        self.lawyer_identity = get_authenticated_lawyer_identity(self.lawyer)
        self.client_identity = get_authenticated_client_identity(self.client_a)
        self.case_type = CaseListValue.objects.create(
            kind=CaseListValue.Kind.TYPE,
            label="حقوقی",
        )
        self.stage = CaseListValue.objects.create(
            kind=CaseListValue.Kind.STAGE,
            label="بدوی",
        )
        self.case_a = self._create_case(self.profile_a, "پروندهٔ موکل الف")
        self.case_b = self._create_case(self.profile_b, "پروندهٔ موکل ب")

    def _create_case(self, profile, title):
        reference = resolve_case_client_profile(
            profile.pk,
            identity=self.lawyer_identity,
        )
        return create_case(
            identity=self.lawyer_identity,
            client_profile_reference=reference,
            title=title,
            case_type_id=self.case_type.pk,
            stage_id=self.stage.pk,
            opened_on=date(2025, 3, 21),
        )

    def _deadline(self, case=None, *, due_at=None, status=Deadline.Status.PENDING):
        due_at = due_at or timezone.now() + timedelta(days=1)
        return create_deadline(
            identity=self.lawyer_identity,
            case_id=(case or self.case_a).pk,
            title="ثبت دادخواست",
            description="شرح آزمایشی",
            due_at=due_at,
            priority=Deadline.Priority.HIGH,
            status=status,
        )

    def test_create_update_status_and_audit_keep_deadline_attached_to_case(self):
        due_at = timezone.make_aware(
            datetime(2026, 4, 10, 12, 30),
            ZoneInfo("Asia/Tehran"),
        )
        deadline = self._deadline(due_at=due_at)

        self.assertEqual(deadline.case_id, self.case_a.pk)
        self.assertEqual(deadline.status, Deadline.Status.PENDING)
        self.assertEqual(deadline.priority, Deadline.Priority.HIGH)
        self.assertEqual(
            DeadlineAuditEvent.objects.filter(
                deadline=deadline,
                action=DeadlineAuditEvent.Action.CREATED,
            ).count(),
            1,
        )

        updated_at = due_at + timedelta(days=2)
        deadline = update_deadline(
            identity=self.lawyer_identity,
            deadline_id=deadline.pk,
            case_id=self.case_b.pk,
            title="نسخهٔ اصلاح‌شده",
            description="شرح جدید",
            due_at=updated_at,
            priority=Deadline.Priority.URGENT,
            status=Deadline.Status.COMPLETED,
        )
        self.assertEqual(deadline.case_id, self.case_b.pk)
        self.assertEqual(deadline.title, "نسخهٔ اصلاح‌شده")
        self.assertEqual(deadline.status, Deadline.Status.COMPLETED)
        self.assertEqual(deadline.updated_by_id, self.lawyer.pk)
        audit = deadline.audit_events.latest("occurred_at")
        self.assertEqual(audit.action, DeadlineAuditEvent.Action.STATUS_CHANGED)
        self.assertIn("case", audit.changed_fields)
        self.assertIn("status", audit.changed_fields)
        self.assertIn("description", audit.changed_fields)
        self.assertNotIn("شرح جدید", audit.changed_fields)

    def test_service_rejects_client_identity_and_naive_deadline_datetime(self):
        with self.assertRaises(PermissionDenied):
            create_deadline(
                identity=self.client_identity,
                case_id=self.case_a.pk,
                title="مهلت",
                description="",
                due_at=timezone.now(),
            )

        with self.assertRaises(ValidationError):
            self._deadline(due_at=datetime(2026, 4, 10, 12, 30))

    def test_soft_delete_hides_deadline_without_removing_record_or_audit(self):
        deadline = self._deadline()

        soft_delete_deadline(
            identity=self.lawyer_identity,
            deadline_id=deadline.pk,
        )

        self.assertTrue(Deadline.objects.filter(pk=deadline.pk).exists())
        self.assertEqual(
            list_deadlines_for_lawyer(identity=self.lawyer_identity).count(),
            0,
        )
        self.assertTrue(
            DeadlineAuditEvent.objects.filter(
                deadline=deadline,
                action=DeadlineAuditEvent.Action.SOFT_DELETED,
            ).exists()
        )
        with self.assertRaises(Deadline.DoesNotExist):
            get_deadline_for_lawyer(
                identity=self.lawyer_identity,
                deadline_id=deadline.pk,
            )

    def test_dashboard_groups_local_today_upcoming_overdue_and_completed(self):
        local_zone = ZoneInfo("Asia/Tehran")
        with timezone.override(local_zone):
            now = timezone.make_aware(datetime(2026, 4, 10, 9, 0), local_zone)
            self._deadline(
                due_at=now - timedelta(minutes=1),
            )
            today = self._deadline(
                due_at=now + timedelta(minutes=1),
            )
            upcoming = self._deadline(
                due_at=now + timedelta(days=2),
            )
            tomorrow_start = timezone.make_aware(
                datetime(2026, 4, 11, 0, 0),
                local_zone,
            )
            tomorrow = self._deadline(due_at=tomorrow_start)
            week_boundary = self._deadline(due_at=now + timedelta(days=7))
            self._deadline(
                due_at=now + timedelta(days=8),
            )
            self._deadline(
                due_at=now + timedelta(days=1),
                status=Deadline.Status.COMPLETED,
            )
            context = get_lawyer_dashboard(
                identity=self.lawyer_identity,
                now=now,
            )

        self.assertEqual(context["today_deadline_count"], 1)
        self.assertEqual(
            [deadline.pk for deadline in context["today_deadlines"]],
            [today.pk],
        )
        self.assertEqual(context["upcoming_deadline_count"], 3)
        self.assertEqual(
            [deadline.pk for deadline in context["upcoming_deadlines"]],
            [tomorrow.pk, upcoming.pk, week_boundary.pk],
        )
        self.assertEqual(context["overdue_deadline_count"], 1)
        self.assertEqual(context["completed_deadline_count"], 1)
        self.assertEqual(context["active_case_count"], 2)
        self.assertEqual(
            [
                (point["date"], point["count"])
                for point in context["weekly_deadline_chart"]
            ],
            [
                (date(2026, 4, 10), 1),
                (date(2026, 4, 11), 1),
                (date(2026, 4, 12), 1),
                (date(2026, 4, 13), 0),
                (date(2026, 4, 14), 0),
                (date(2026, 4, 15), 0),
                (date(2026, 4, 16), 0),
                (date(2026, 4, 17), 1),
            ],
        )

    def test_form_accepts_persian_jalali_date_and_local_time(self):
        due_date = date(2026, 4, 10)
        jalali_value = jdatetime.date.fromgregorian(date=due_date).strftime(
            "%Y/%m/%d"
        ).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        form = DeadlineForm(
            {
                "case": str(self.case_a.pk),
                "title": "جلسهٔ رسیدگی",
                "description": "",
                "due_date": jalali_value,
                "due_time": "12:45",
                "priority": Deadline.Priority.NORMAL,
            },
            identity=self.lawyer_identity,
        )

        self.assertTrue(form.is_valid(), form.errors)
        due_at = form.cleaned_data["due_at"]
        self.assertTrue(timezone.is_aware(due_at))
        with timezone.override(ZoneInfo("Asia/Tehran")):
            local_due_at = timezone.localtime(due_at)
        self.assertEqual(local_due_at.date(), due_date)
        self.assertEqual(local_due_at.time().replace(tzinfo=None), time(12, 45))

    def test_deadline_case_choices_show_case_titles(self):
        form = DeadlineForm(identity=self.lawyer_identity)

        choices = {
            str(value): label
            for value, label in form.fields["case"].choices
        }

        self.assertEqual(choices[str(self.case_a.pk)], self.case_a.title)

    def test_form_rejects_invalid_jalali_dates(self):
        form = DeadlineForm(
            {
                "case": str(self.case_a.pk),
                "title": "جلسهٔ رسیدگی",
                "description": "",
                "due_date": "۱۴۰۵/۱۳/۰۱",
                "due_time": "12:45",
                "priority": Deadline.Priority.NORMAL,
            },
            identity=self.lawyer_identity,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("due_date", form.errors)

    def test_dashboard_counts_real_case_statuses_and_hides_cancelled_deadlines(self):
        self.case_b.status = Case.Status.ARCHIVED
        self.case_b.save(update_fields=("status",))
        self._deadline(status=Deadline.Status.CANCELLED)

        context = get_lawyer_dashboard(identity=self.lawyer_identity)

        self.assertEqual(context["active_case_count"], 1)
        self.assertEqual(context["archived_case_count"], 1)
        self.assertEqual(context["today_deadline_count"], 0)
        self.assertEqual(context["upcoming_deadline_count"], 0)
        self.assertEqual(context["overdue_deadline_count"], 0)

    def test_dashboard_status_chart_counts_visible_deadlines_only(self):
        self._deadline(status=Deadline.Status.PENDING)
        pending_to_delete = self._deadline(status=Deadline.Status.PENDING)
        self._deadline(status=Deadline.Status.COMPLETED)
        self._deadline(status=Deadline.Status.CANCELLED)
        soft_delete_deadline(
            identity=self.lawyer_identity,
            deadline_id=pending_to_delete.pk,
        )

        context = get_lawyer_dashboard(identity=self.lawyer_identity)

        self.assertEqual(context["deadline_status_total"], 3)
        self.assertEqual(
            {
                segment["status"]: segment["count"]
                for segment in context["deadline_status_chart"]
            },
            {
                Deadline.Status.PENDING: 1,
                Deadline.Status.COMPLETED: 1,
                Deadline.Status.CANCELLED: 1,
            },
        )


class DeadlineServiceTests(DeadlineTestDataMixin, TestCase):
    pass


class DeadlineViewTests(TestCase):
    setUp = DeadlineTestDataMixin.setUp
    _create_case = DeadlineTestDataMixin._create_case
    _deadline = DeadlineTestDataMixin._deadline

    def _lawyer_web_client(self):
        client = Client()
        client.force_login(self.lawyer)
        session = client.session
        session["lawyer_mfa_user_id"] = str(self.lawyer.pk)
        session.save()
        return client

    def test_lawyer_can_create_edit_view_and_change_deadline_status(self):
        client = self._lawyer_web_client()
        due_date = jdatetime.date.fromgregorian(
            date=date(2026, 4, 10)
        ).strftime("%Y/%m/%d")
        response = client.post(
            reverse("deadlines_panel:deadline_create"),
            {
                "case": str(self.case_a.pk),
                "title": "تحویل لایحه",
                "description": "شرح",
                "due_date": due_date,
                "due_time": "14:30",
                "priority": Deadline.Priority.HIGH,
            },
        )
        self.assertEqual(response.status_code, 302)
        deadline = Deadline.objects.get(case=self.case_a)
        detail_url = reverse(
            "deadlines_panel:deadline_detail",
            kwargs={"deadline_id": deadline.pk},
        )
        self.assertEqual(client.get(detail_url).status_code, 200)

        edited_date = jdatetime.date.fromgregorian(
            date=date(2026, 4, 11)
        ).strftime("%Y/%m/%d")
        response = client.post(
            reverse(
                "deadlines_panel:deadline_edit",
                kwargs={"deadline_id": deadline.pk},
            ),
            {
                "case": str(self.case_a.pk),
                "title": "تحویل لایحهٔ تکمیل‌شده",
                "description": "ویرایش",
                "due_date": edited_date,
                "due_time": "15:00",
                "priority": Deadline.Priority.URGENT,
                "status": Deadline.Status.COMPLETED,
            },
        )
        self.assertEqual(response.status_code, 302)
        deadline.refresh_from_db()
        self.assertEqual(deadline.status, Deadline.Status.COMPLETED)
        self.assertEqual(deadline.title, "تحویل لایحهٔ تکمیل‌شده")
        self.assertTrue(
            deadline.audit_events.filter(
                action=DeadlineAuditEvent.Action.STATUS_CHANGED
            ).exists()
        )
        response = client.post(
            reverse(
                "deadlines_panel:deadline_status",
                kwargs={"deadline_id": deadline.pk},
            ),
            {"status": Deadline.Status.CANCELLED},
        )
        self.assertEqual(response.status_code, 302)
        deadline.refresh_from_db()
        self.assertEqual(deadline.status, Deadline.Status.CANCELLED)

    def test_client_cannot_access_lawyer_deadlines_or_create_them(self):
        deadline = self._deadline()
        client = Client()
        client.force_login(self.client_a)
        routes = (
            reverse("deadlines_panel:dashboard"),
            reverse("deadlines_panel:deadline_list"),
            reverse("deadlines_panel:deadline_create"),
            reverse(
                "deadlines_panel:deadline_detail",
                kwargs={"deadline_id": deadline.pk},
            ),
        )
        for route in routes:
            with self.subTest(route=route):
                response = client.get(route)
                self.assertEqual(response.status_code, 403)

    def test_delete_endpoint_is_post_only_and_soft_deletes(self):
        deadline = self._deadline()
        client = self._lawyer_web_client()
        delete_url = reverse(
            "deadlines_panel:deadline_delete",
            kwargs={"deadline_id": deadline.pk},
        )
        self.assertEqual(client.get(delete_url).status_code, 405)
        response = client.post(delete_url)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Deadline.objects.filter(pk=deadline.pk).exists())
        self.assertIsNotNone(Deadline.objects.get(pk=deadline.pk).deleted_at)

    def test_dashboard_and_list_render_empty_states_and_case_filter(self):
        client = self._lawyer_web_client()
        dashboard_response = client.get(
            reverse("deadlines_panel:dashboard")
        )
        self.assertEqual(dashboard_response.status_code, 200)
        self.assertContains(dashboard_response, "مهلت عقب‌افتاده‌ای وجود ندارد.")
        self.assertContains(
            dashboard_response,
            "هنوز مهلتی برای تحلیل وجود ندارد.",
        )
        self.assertContains(dashboard_response, "deadline-status-pie")
        self.assertContains(
            dashboard_response,
            "برای امروز و هفت روز آینده مهلتِ در انتظار ثبت نشده است.",
        )
        self.assertContains(dashboard_response, self.case_a.title)

        deadline = self._deadline(self.case_b)
        list_response = client.get(
            reverse("deadlines_panel:deadline_list"),
            {"case_id": str(self.case_b.pk)},
        )
        self.assertEqual(list_response.status_code, 200)
        self.assertContains(list_response, deadline.title)
        self.assertNotContains(list_response, self.case_a.title)
        invalid_filter_response = client.get(
            reverse("deadlines_panel:deadline_list"),
            {"case_id": "not-a-uuid"},
        )
        self.assertEqual(invalid_filter_response.status_code, 200)
        self.assertNotContains(invalid_filter_response, deadline.title)

    def test_dashboard_renders_chart_series_for_real_deadline_data(self):
        client = self._lawyer_web_client()
        deadline = self._deadline(
            due_at=timezone.now() + timedelta(days=1),
        )

        response = client.get(reverse("deadlines_panel:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="weekly-deadline-bar"')
        self.assertContains(response, 'class="deadline-status-pie"')
        self.assertContains(response, deadline.get_status_display())


class EmptyDeadlineDashboardTests(TestCase):
    def test_dashboard_renders_empty_case_state(self):
        lawyer = User.objects.create_superuser(
            mobile="09127770111",
            password="Secure-test-Password-837!",
        )
        client = Client()
        client.force_login(lawyer)
        session = client.session
        session["lawyer_mfa_user_id"] = str(lawyer.pk)
        session.save()

        response = client.get(reverse("deadlines_panel:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "پرونده‌ای برای نمایش وجود ندارد.")
        self.assertContains(response, "مهلت عقب‌افتاده‌ای وجود ندارد.")
        self.assertContains(response, "هنوز مهلتی برای تحلیل وجود ندارد.")
