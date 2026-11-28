from datetime import datetime

import jdatetime
from django import forms
from django.utils import timezone

from apps.cases.services import list_cases_for_lawyer
from apps.deadlines.models import Deadline


_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


class JalaliDateField(forms.DateField):
    widget = forms.TextInput(attrs={"placeholder": "۱۴۰۵/۰۱/۳۱"})

    def to_python(self, value):
        if not value:
            return None
        if not isinstance(value, str):
            return super().to_python(value)
        normalized = value.translate(_PERSIAN_DIGITS).strip().replace("-", "/")
        try:
            return jdatetime.date.strptime(normalized, "%Y/%m/%d").togregorian()
        except (ValueError, OverflowError) as error:
            raise forms.ValidationError(
                "تاریخ را به‌شکل سال/ماه/روز شمسی وارد کنید.",
                code="invalid_jalali_date",
            ) from error

    def prepare_value(self, value):
        if not value:
            return value
        if isinstance(value, str):
            value = self.to_python(value)
        return jdatetime.date.fromgregorian(date=value).strftime("%Y/%m/%d")


class DeadlineForm(forms.Form):
    title = forms.CharField(label="عنوان", max_length=200)
    description = forms.CharField(
        label="توضیحات",
        max_length=4_000,
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    due_date = JalaliDateField(label="تاریخ سررسید")
    due_time = forms.TimeField(
        label="ساعت سررسید",
        input_formats=("%H:%M",),
        widget=forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
    )
    priority = forms.ChoiceField(
        label="اولویت",
        choices=Deadline.Priority.choices,
    )

    def __init__(self, *args, identity, deadline=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["case"] = forms.ModelChoiceField(
            label="پرونده",
            queryset=list_cases_for_lawyer(
                identity=identity,
            ).order_by("title"),
        )
        if deadline is None:
            self.fields["priority"].initial = Deadline.Priority.NORMAL
        else:
            local_due_at = timezone.localtime(deadline.due_at)
            self.initial.update(
                {
                    "case": deadline.case_id,
                    "title": deadline.title,
                    "description": deadline.description,
                    "due_date": local_due_at.date(),
                    "due_time": local_due_at.time().replace(tzinfo=None),
                    "priority": deadline.priority,
                }
            )
            self.fields["status"] = forms.ChoiceField(
                label="وضعیت",
                choices=Deadline.Status.choices,
                initial=deadline.status,
            )

    def clean(self):
        cleaned_data = super().clean()
        due_date = cleaned_data.get("due_date")
        due_time = cleaned_data.get("due_time")
        if due_date and due_time:
            local_naive_due_at = datetime.combine(due_date, due_time)
            cleaned_data["due_at"] = timezone.make_aware(
                local_naive_due_at,
                timezone.get_current_timezone(),
            )
        return cleaned_data


class DeadlineStatusForm(forms.Form):
    status = forms.ChoiceField(
        label="وضعیت",
        choices=Deadline.Status.choices,
    )


class DeadlineFilterForm(forms.Form):
    status = forms.ChoiceField(
        label="وضعیت",
        choices=(("", "همهٔ وضعیت‌ها"), *Deadline.Status.choices),
        required=False,
    )
    case_id = forms.UUIDField(
        label="شناسهٔ پرونده",
        required=False,
        widget=forms.HiddenInput,
    )
