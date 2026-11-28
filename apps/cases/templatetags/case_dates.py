import jdatetime
from django import template

register = template.Library()


@register.filter
def jalali_date(value):
    if value is None:
        return ""
    return jdatetime.date.fromgregorian(date=value).strftime("%Y/%m/%d")
