# Lawyer Office Website & Automation — Copilot-ready project

The supplied homepage at `app/templates/public/index.html` may be modified for limited integration with existing application features through Phase 3. Its existing visual identity, layout, typography, colors, imagery, animations, and responsive behavior must be preserved. The previous byte-for-byte checksum requirement is superseded and retained only as historical information.

## تصمیم فنی نهایی

- Python 3.12 + Django 5.2 LTS
- Django Templates + HTML/CSS/Vanilla JS؛ HTMX فقط در صورت نیاز واقعی به partial update
- SQLite با WAL و پشتیبانی FTS5؛ جست‌وجوی FTS5 در Phase 7 پیاده‌سازی می‌شود
- پردازش پس‌زمینه با جدول‌های job/outbox در همان SQLite و workerهای management command؛ زمان‌بندی با systemd timer/cron
- OCR محلی: استخراج لایه متن PDF، سپس Tesseract با `fas+eng`
- استقرار: یک VPS و دامنه و پوشه فایل و کلید مستقل برای هر وکیل؛ بدون SaaS و multi-tenant
- بدون React، Redis، Celery، Docker اجباری، microservices، Kubernetes و LLM/API در فاز اول

## چرا این اجماع؟

نمونه‌ی Django، شروع سریع‌تر و مصرف توکن کمتر Copilot را با یک زبان و ابزارهای یکپارچه فراهم می‌کند. از معماری .NET نمونه‌ی دوم، مرزبندی ماژول‌ها، Contracts، outbox، idempotency، تست معماری، جداسازی نصب هر وکیل و سیاست‌های امنیتی دقیق حفظ شده است. برای کاهش هزینه‌ی عملیات VPS و تعداد اجزای قابل‌خرابی، PostgreSQL/Redis/Celery با SQLite + job table + systemd جایگزین شده‌اند؛ اگر بار واقعی از ظرفیت SQLite گذشت، مهاجرت به PostgreSQL یک ADR جدید می‌خواهد.

## اجرای محلی

صفحهٔ اصلی و ورودها از Django سرو می‌شوند. فایل [app/templates/public/index.html](app/templates/public/index.html) را با Live Server یا مسیر `file://` باز نکنید؛ تگ‌های template در آن حالت پردازش نمی‌شوند.

PowerShell را در ریشه‌ی repository باز کنید و یک مقدار محرمانه‌ی محلی را در environment قرار دهید؛ مقدار واقعی را در repository ذخیره نکنید:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade "pip==26.2.0"
python -m pip install --require-hashes -r requirements.lock.txt
$env:DJANGO_SECRET_KEY = "<یک مقدار تصادفی محلی>"
$bytes = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$rng.GetBytes($bytes)
$env:TOTP_ENCRYPTION_KEY = [Convert]::ToBase64String($bytes)
$rng.Dispose()
$archiveBytes = New-Object byte[] 32
$archiveRng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$archiveRng.GetBytes($archiveBytes)
$env:ARCHIVE_ENCRYPTION_KEYS = '{"1":"' + [Convert]::ToBase64String($archiveBytes) + '"}'
$archiveRng.Dispose()
$env:ARCHIVE_ACTIVE_KEY_VERSION = "1"
$env:ARCHIVE_STORAGE_ROOT = Join-Path $PWD "var\private\archive"
$env:DJANGO_SETTINGS_MODULE = "config.settings.local"
python manage.py migrate
python manage.py create_lawyer
python manage.py runserver
```

سپس به آدرس‌های زیر بروید:

- صفحهٔ عمومی: `http://127.0.0.1:8000/`
- ورود موکل: `http://127.0.0.1:8000/Account/Login`
- ورود وکیل: `http://127.0.0.1:8000/Account/LawyerLogin`

از VS Code می‌توان با configuration `Django: local server` سرور را اجرا کرد؛ این configuration کلید محرمانه را به‌صورت ورودی غیرقابل‌نمایش درخواست می‌کند و آن را در فایل repository ذخیره نمی‌کند.

در توسعه، OTP فقط با `DEBUG=True` در پاسخ محلی نمایش داده می‌شود. Phase 1 آداپتر پیامک production ارائه نمی‌کند؛ تا پیکربندی یک backend معتبر، ارسال OTP در production عمداً unavailable است. کلیدهای بالا فقط برای محیط محلی‌اند؛ برای production کلیدهای مستقل و پایدار را در secret file/environment امن تنظیم کنید. فایل `.env.example` نمونهٔ نام متغیرهاست و خودکار بارگذاری نمی‌شود.

## آماده‌سازی staging (هنوز deploy نشده)

پیکربندی اختیاری Render + Neon در شاخهٔ `deployment/staging-preparation` آماده شده است؛ این کار به معنی deploy، اجرای migration، یا تأیید آمادگی برای دادهٔ واقعی نیست. در production/staging باید `DJANGO_SETTINGS_MODULE=config.settings.staging` و `DEPLOYMENT_ENV=staging` صریح باشند؛ SQLite فقط برای local باقی می‌ماند. جزئیات build/start، نام متغیرهای محیطی، storage خصوصی پایدار، محدودیت OTP و مراحل دستی در [راهنمای Deployment](docs/DEPLOYMENT.md) است.

تا زمانی که آزمون رقابتی LoginAttempt روی PostgreSQL و اعتماد امن به proxy در Render تأیید نشده، staging را برای دسترسی عمومی به ورود یا دادهٔ موکل آماده تلقی نکنید. سرویس رایگان Render فایل‌سیستم پایدار ندارد؛ برای آزمون Archive به دیسک خصوصی پایدار در طرح واجد شرایط نیاز است.

### تنظیمات امنیتی Production

- برای TOTP از `TOTP_ENCRYPTION_KEYS` به‌شکل JSON نسخه‌دار، مثلاً `{"1":"<base64-key>"}` و `TOTP_ACTIVE_KEY_VERSION=1` استفاده کنید. هر کلید باید Base64 از دقیقاً ۳۲ بایت تصادفی باشد و مستقل از `DJANGO_SECRET_KEY` تولید شود؛ startup استفادهٔ مجدد از material یکسان را رد می‌کند. کلید legacy در `TOTP_ENCRYPTION_KEY` فقط به‌عنوان نسخهٔ `1` خوانده می‌شود.
- هنگام چرخش، ابتدا backup رمزگذاری‌شدهٔ دیتابیس و keyring را تهیه و روی یک محیط جدا restore-test کنید. `--backup-verified` فقط تأیید اپراتور است و backup را بررسی نمی‌کند. کلیدهای قبلی را تا پس از چرخش، بررسی همهٔ رکوردها و restore-test یک backup پس از چرخش نگه دارید:

  ```powershell
  python manage.py rotate_totp_key --backup-verified
  ```

  همهٔ نسخه‌های قدیمی باید در keyring باقی بمانند تا بازیابی پس از چرخش تأیید شود. فرمان هیچ کلیدی را حذف نمی‌کند. migration حاوی وضعیت replay/version عمداً قابل downgrade نیست؛ برای rollback نسخهٔ برنامه، دیتابیس و keyring هم‌نسخه را از backup بازیابی کنید.

- محدودیت پیش‌فرض درخواست OTP در بازهٔ ۱۵ دقیقه: ۳ درخواست برای هر موبایل، ۱۰ برای هر IP و ۱۰۰ درخواست کلی. برای پروکسی، `OTP_TRUSTED_PROXY_IPS` را فقط با IP/CIDRهای صریحاً مورداعتماد تنظیم کنید. `DJANGO_TRUST_PROXY_HEADERS=1` فقط وقتی مجاز است که همین شبکه‌ها تعیین شده باشند، proxy ورودی‌های `X-Forwarded-*` کاربر را پاک کند و origin برنامه مستقیماً از اینترنت قابل‌دسترسی نباشد. headerهای ارسالی از IPهای دیگر نادیده گرفته می‌شوند.
- Production به HTTPS نیاز دارد؛ redirect و HSTS یک‌ساله فعال‌اند. اگر TLS در reverse proxy خاتمه می‌یابد، `DJANGO_TRUST_PROXY_HEADERS=1` و allowlist بالا را تنظیم کنید. HSTS برای زیردامنه‌ها و preload خاموش است؛ آن‌ها را بدون تأیید TLS همهٔ زیردامنه‌ها فعال نکنید.
- `DJANGO_ALLOWED_HOSTS` باید hostnameهای صریح داشته باشد؛ مقدار خالی یا `*` در Production رد می‌شود. در صورت نیاز، `CSRF_TRUSTED_ORIGINS` را فقط با originهای `https://` تنظیم کنید.
- ورود Admin و ورود وکیل از شمارندهٔ مشترک تلاش ناموفق و قفل ۱۵ دقیقه‌ای استفاده می‌کنند؛ MFA وکیل همچنان برای هر مسیر خصوصی اجباری است.
- `ARCHIVE_ENCRYPTION_KEYS` یک keyring JSON مستقل با کلیدهای ۳۲ بایتی Base64 و نسخه‌های عددی است؛ `ARCHIVE_ACTIVE_KEY_VERSION` نسخهٔ جدید را تعیین می‌کند. آن را از TOTP و `DJANGO_SECRET_KEY` جداگانه تولید و در secret store نگه دارید. برای چرخش، backup جفت‌شدهٔ database/ciphertext/keyring را واقعاً restore-test کنید، همهٔ KEKهای قدیمی و جدید را حفظ کنید و سپس `python manage.py rotate_archive_key --backup-verified` را اجرا کنید. این flag فقط attestation اپراتور است و backup را بررسی نمی‌کند. هیچ کلیدی خودکار حذف نمی‌شود؛ حذف فقط پس از اثبات بازیابی تمام فایل‌ها و backupهای وابسته بدون کلید قدیمی و تأیید مستقل مجاز است.

رویهٔ backup، restore و rollback با جزئیات در [راهنمای Deployment](docs/DEPLOYMENT.md) آمده است.

## ترتیب مستندات

- `docs/PROJECT_SPEC.md`: محدوده محصول
- `docs/ARCHITECTURE.md`: ساختار و مرزهای ماژولار
- `docs/DATA_MODEL.md`: مالکیت داده
- `docs/PIPELINES.md`: گردش‌های اصلی
- `docs/SECURITY.md`: الزامات امنیت و حریم خصوصی
- `docs/PERSIAN.md`: قواعد فارسی و شمسی
- `docs/ROADMAP.md`: فازها و معیار عبور
- `docs/DECISIONS.md`: تصمیم‌های معماری
- `docs/modules/`: مشخصات تفصیلی هر ماژول

## هشدار اجرایی

زیرساخت Phase 0، Identity/Clients از Phase 1 و برش Cases/Archive از Phase 2 پیاده‌سازی شده‌اند. قالب رمزگذاری‌شدهٔ Archive و قرارداد KEK تأیید شده‌اند؛ رمزنگاری، ذخیرهٔ خصوصی ciphertext، integrity-checked download، version pointer و بازگردانی نسخه پیاده‌سازی شده‌اند. آپلود وکیل برای PDF/JPEG/PNG/DOCX تا 100 MiB با staging خصوصی، بررسی امضا/ساختار پایه و رمزنگاری Archive فعال است. این بررسی سبک parser کامل یا sandbox نیست و کشف تمام فایل‌های رمزدار/خراب را تضمین نمی‌کند؛ هیچ preview، استخراج، OCR یا پردازش خودکار انجام نمی‌شود. جزئیات و محدودیت‌ها در `docs/ARCHIVE_FORMAT_PROPOSAL.md` آمده است.

پیامک production، پرداخت، تلگرام، OCR و قابلیت‌های فازهای بعدی ارائه نشده‌اند و نباید فعال یا قابل ادعا تلقی شوند. نصب CI از `requirements.lock.txt` نسخه‌قفل‌شده و hashدار استفاده می‌کند. آزمون محلی روی Python 3.12 اجرا می‌شود؛ اجرای واقعی GitHub Actions فقط پس از اتصال remote قابل تأیید است. وضعیت بازبینی dependency advisories و محدودیت‌های اعتبارسنجی Upload در `docs/ARCHIVE_FORMAT_PROPOSAL.md` ثبت می‌شود. پیش از ورود اطلاعات واقعی موکل، بازبینی امنیتی مستقل لازم است.
