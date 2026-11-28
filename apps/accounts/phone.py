import re
import unicodedata

from django.core.exceptions import ValidationError


_DIGIT_TRANSLATION = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789",
)
_MOBILE_PATTERN = re.compile(r"09[0-9]{9}\Z")


def normalize_mobile(value):
    if not isinstance(value, str):
        raise ValidationError("شماره موبایل معتبر نیست.", code="invalid_mobile")

    mobile = unicodedata.normalize("NFKC", value).translate(_DIGIT_TRANSLATION)
    mobile = re.sub(r"[\s().-]", "", mobile)
    if mobile.startswith("+98"):
        mobile = "0" + mobile[3:]
    elif mobile.startswith("0098"):
        mobile = "0" + mobile[4:]

    if not _MOBILE_PATTERN.fullmatch(mobile):
        raise ValidationError("شماره موبایل معتبر نیست.", code="invalid_mobile")
    return mobile
