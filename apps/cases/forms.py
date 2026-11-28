from datetime import date, datetime

import jdatetime
from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q

from apps.cases.models import CaseEvent, CaseListValue


_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


class JalaliDateField(forms.DateField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("input_formats", ("%Y/%m/%d",))
        kwargs.setdefault("widget", forms.TextInput(attrs={"placeholder": "۱۴۰۵/۰۱/۳۱"}))
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        if not value:
            return None
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if not isinstance(value, str):
            raise ValidationError(
                "تاریخ را به‌شکل سال/ماه/روز شمسی وارد کنید.",
                code="invalid_jalali_date",
            )
        normalized = value.translate(_PERSIAN_DIGITS).strip().replace("-", "/")
        try:
            jalali_value = jdatetime.date.strptime(normalized, "%Y/%m/%d")
            return jalali_value.togregorian()
        except (ValueError, OverflowError) as error:
            raise ValidationError(
                "تاریخ را به‌شکل سال/ماه/روز شمسی وارد کنید.",
                code="invalid_jalali_date",
            ) from error

    def prepare_value(self, value):
        if not value:
            return value
        gregorian = self.to_python(value) if isinstance(value, str) else value
        return jdatetime.date.fromgregorian(date=gregorian).strftime("%Y/%m/%d")


class CaseCreateForm(forms.Form):
    client_profile_id = forms.UUIDField(label="موکل")
    title = forms.CharField(label="عنوان پرونده", max_length=200)
    case_type_id = forms.ModelChoiceField(
        label="نوع پرونده",
        queryset=CaseListValue.objects.none(),
    )
    stage_id = forms.ModelChoiceField(
        label="مرحله",
        queryset=CaseListValue.objects.none(),
    )
    opened_on = JalaliDateField(label="تاریخ شروع")
    court_branch = forms.CharField(label="شعبه", max_length=200, required=False)
    case_number = forms.CharField(label="شماره پرونده", max_length=100, required=False)
    short_note = forms.CharField(
        label="توضیح کوتاه",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, *args, client_profiles=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.client_profiles = client_profiles
        self.fields["client_profile_id"].widget = forms.Select(
            choices=[
                ("", "انتخاب موکل"),
                *((str(profile.profile_id), profile.full_name) for profile in client_profiles),
            ]
        )
        self.fields["case_type_id"].queryset = CaseListValue.objects.filter(
            kind=CaseListValue.Kind.TYPE,
            is_active=True,
        )
        self.fields["stage_id"].queryset = CaseListValue.objects.filter(
            kind=CaseListValue.Kind.STAGE,
            is_active=True,
        )


class CaseUpdateForm(forms.Form):
    title = forms.CharField(label="عنوان پرونده", max_length=200)
    case_type_id = forms.ModelChoiceField(
        label="نوع پرونده",
        queryset=CaseListValue.objects.none(),
    )
    stage_id = forms.ModelChoiceField(
        label="مرحله",
        queryset=CaseListValue.objects.none(),
    )
    opened_on = JalaliDateField(label="تاریخ شروع")
    court_branch = forms.CharField(label="شعبه", max_length=200, required=False)
    case_number = forms.CharField(label="شماره پرونده", max_length=100, required=False)
    short_note = forms.CharField(
        label="توضیح کوتاه",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, *args, case, **kwargs):
        super().__init__(*args, **kwargs)
        self.case = case
        self.initial.update(
            {
                "title": case.title,
                "case_type_id": case.case_type_id,
                "stage_id": case.stage_id,
                "opened_on": case.opened_on,
                "court_branch": case.court_branch,
                "case_number": case.case_number,
                "short_note": case.short_note,
            }
        )
        type_ids = [case.case_type_id]
        stage_ids = [case.stage_id]
        self.fields["case_type_id"].queryset = CaseListValue.objects.filter(
            kind=CaseListValue.Kind.TYPE,
        ).filter(
            Q(is_active=True) | Q(pk__in=type_ids)
        )
        self.fields["stage_id"].queryset = CaseListValue.objects.filter(
            kind=CaseListValue.Kind.STAGE,
        ).filter(
            Q(is_active=True) | Q(pk__in=stage_ids)
        )


class CaseCloseForm(forms.Form):
    closed_on = JalaliDateField(label="تاریخ پایان")
    outcome_id = forms.ModelChoiceField(
        label="نتیجه",
        queryset=CaseListValue.objects.none(),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["outcome_id"].queryset = CaseListValue.objects.filter(
            kind=CaseListValue.Kind.OUTCOME,
            is_active=True,
        )


class CaseNoteForm(forms.Form):
    body = forms.CharField(
        label="یادداشت داخلی",
        widget=forms.Textarea(attrs={"rows": 4}),
    )


class CaseEventForm(forms.Form):
    kind = forms.ChoiceField(label="نوع رویداد", choices=CaseEvent.Kind.choices)
    event_date = JalaliDateField(label="تاریخ")
    event_time = forms.TimeField(label="ساعت", required=False)
    title = forms.CharField(label="عنوان", max_length=200)
    note = forms.CharField(
        label="توضیح",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class CaseListValueForm(forms.Form):
    kind = forms.ChoiceField(label="گروه", choices=CaseListValue.Kind.choices)
    label = forms.CharField(label="عنوان", max_length=100)
