# Persian text, RTL and Jalali rules

- HTML documents use `lang=fa`, `dir=rtl`; phone/email/IDs use LTR isolation (`bdi`/`dir=auto`).
- Preserve original user text. Normalized text is a separate derivative used only for search/comparison.
- Normalize Arabic/Persian Yeh and Kaf, Arabic/Persian digits, diacritics, tatweel, zero-width formatting marks and whitespace. Make normalization deterministic and idempotent.
- Search must handle Persian/Arabic/Latin digits and forms such as «می‌شود»، «می شود»، «میشود».
- Store timestamps UTC-aware; store court dates as date-only values. Convert/display Jalali only at the UI boundary.
- Validate Jalali month lengths and leap years against a trusted official dataset; do not infer public holidays.
- Saturday is first day of week; Friday is weekend.
- Persian numerals in display; accept Persian, Arabic and Latin numerals in input.
- Mixed Persian/Latin text must remain readable; use `bdi` or `dir=auto`.
- Anonymization is risk reduction, not a guarantee. Known structured entities first, then tested patterns for national ID, mobile, landline, email, IBAN, card and address. Preview all substitutions and require lawyer confirmation.
