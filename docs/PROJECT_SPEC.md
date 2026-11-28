# Project specification

## Product and deployment

وب‌سایت عمومی و پنل خصوصی برای یک دفتر وکالت. هر وکیل نصب مستقل دارد: دامنه، VPS، دیتابیس، فایل‌ها، کلیدها، تنظیمات و بکاپ جدا. این محصول در فاز اول SaaS یا multi-tenant نیست.

## Roles

- LAWYER: مالک نصب و مدیر اصلی
- STAFF: کارمند با مجوزهای محدود
- CLIENT: موکل؛ فقط داده‌های متعلق به خودش
- SYSTEM: پردازش‌های پس‌زمینه

تمام مجوزها باید سمت سرور اعمال شوند.

## Modules

1. Identity/Accounts: موبایل و OTP برای موکل، ورود امن و 2FA برای وکیل، نقش‌ها و نشست‌ها.
2. Clients: پروفایل حداقلی موکل.
3. Cases: پرونده، وضعیت، مرجع/شعبه، تاریخ‌ها، توضیح و یادداشت.
4. Archive: آپلود، نسخه‌بندی، دانلود مجاز، سطل زباله، بازیابی و پاک‌سازی.
5. Deadlines: ثبت مهلت با ورودی و تأیید وکیل؛ هیچ محاسبه‌ی خودکار قطعی مهلت قانونی.
6. Booking + Payments: بازه‌های رزرو، نگه‌داشت موقت، پرداخت زرین‌پال، تأیید سمت سرور و callback idempotent.
7. Calendar: تقویم ۱۲ ماه شمسی، رویدادهای رسیدگی/مهلت/نوبت و فایل مناسبت‌های سالانه.
8. Notifications: اعلان درون‌برنامه‌ای، SMS و Telegram با رضایت و provider adapters.
9. OCR: PDF text layer first، سپس OCR محلی Tesseract fas+eng؛ بدون API خارجی.
10. Search: FTS5 برای پرونده و متن OCR؛ پرونده‌های مشابه با TF-IDF/cosine.
11. News: RSS فقط پنل وکیل؛ excerpt کوتاه و لینک منبع، نه کپی کامل.
12. Ask AI: ساخت متن، ناشناس‌سازی، preview، تأیید و کپی به clipboard؛ بدون API یا ارسال سروری.
13. Articles: افزونه‌ی اختیاری و خاموش به‌صورت پیش‌فرض؛ انتشار فقط پس از تأیید وکیل.

## Product boundaries

- No multi-tenant SaaS.
- No online Word/PDF editor.
- No public case tracking by code.
- No LLM/AI API, automatic legal advice, automatic deadline creation, or file upload to ChatGPT.
- No native mobile app, microservices, Kubernetes or SPA in phase 1.
- Do not invent credentials, fees, statistics, legal claims, sources, holiday data or integrations.

## Homepage/design contract

The supplied `app/templates/public/index.html` is authorized for limited modification to connect existing application features implemented through Phase 3. Preserve its existing visual identity, including animations, SVG artwork, imagery, typography, colors, layout, spacing, breakpoints, and responsive behavior. Use minimal, theme-consistent navigation links and calls to action. Unrelated redesigns, new features, and Phase 4 work are not authorized. The previous byte-identical preservation requirement is superseded.
