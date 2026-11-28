import jdatetime
from django import template
from django.utils import timezone


register = template.Library()


@register.filter
def jalali_datetime(value):
    if value is None:
        return ""
    local_value = timezone.localtime(value)
    jalali_value = jdatetime.date.fromgregorian(date=local_value.date())
    return f"{jalali_value.strftime('%Y/%m/%d')} {local_value.strftime('%H:%M')}"


@register.filter
def jalali_date(value, date_format="%m/%d"):
    if value is None:
        return ""
    return jdatetime.date.fromgregorian(date=value).strftime(date_format)
