# ماژول ۳: Archive

## وضعیت اجرایی

فرمت `LAWARC01` و قرارداد KEK برای Phase 2 تأیید و پیاده‌سازی شده‌اند. رمزنگاری AES-256-GCM، ذخیرهٔ خصوصی ciphertext، رمزگشایی و دریافت پس از بررسی کامل integrity، version pointer اتمیک و بازیابی نسخهٔ قبلی عملیاتی‌اند. آپلود فقط برای وکیل و با اعتبارسنجی سبکِ محدود به امضا و metadata پایه فعال است؛ این بررسی parser کامل یا sandbox نیست و سلامت کامل فایل را اثبات نمی‌کند. جزئیات و محدودیت‌ها در [مشخصات قالب آرشیو](../ARCHIVE_FORMAT_PROPOSAL.md) آمده است.

## منبع حقیقت و مدل

- `Document.case_id` الزامی است. مسیر موکل فقط `Document → Case → ClientProfile` است.
- `Document` هیچ `client_profile_id`، `ClientId`، `tenant_id` یا شناسهٔ وکیل برای مالکیت تکراری ندارد.
- هر `DocumentVersion` زیر یک Document است و metadata نسخه، نام، اندازه، MIME تشخیص‌داده‌شده، SHA-256، شناسهٔ opaque ذخیره‌سازی، وضعیت، نسخهٔ KEK، نسخهٔ قالب envelope و DEK-wrap را نگه می‌دارد. DEKهای جدید با AES-256-GCM زیر KEK نسخه‌دار wrap می‌شوند؛ ciphertext زیر شناسهٔ opaque و خارج از web root ذخیره می‌شود.
- `Document.current_version` فقط به نسخهٔ آماده اشاره می‌کند. نسخهٔ جدید پس از نوشتن/fsync ciphertext و ثبت `ready` به‌صورت اتمیک جاری می‌شود؛ نسخه‌های قبلی تغییر یا حذف نمی‌شوند.
- `TrashEntry` هر چرخهٔ انتقال به سطل و بازیابی را نگه می‌دارد. `AccessAudit` رویدادهای مشاهده، دریافت، بارگذاری نسخه، تغییر visibility، انتقال، بازیابی و تغییر نسخهٔ جاری را نگه می‌دارد.
- فایل‌های metadata-only قدیمی قابل دریافت نیستند و migration برای آن‌ها ciphertext یا کلید ساختگی نمی‌سازد. آپلود و افزودن نسخه از سرویس موجود استفاده می‌کنند و فایل‌های جدید با همان قالب رمزگذاری‌شده و version pointer قبلی ذخیره می‌شوند.

## Visibility و دسترسی

- پیش‌فرض هر سند جدید `LAWYER_PRIVATE` است.
- فقط اقدام صریح و مجاز وکیل می‌تواند visibility را به `CLIENT_VISIBLE` تغییر دهد؛ هر تغییر ثبت می‌شود.
- مقدار مفقود یا نامعتبر برای موکل خصوصی تلقی می‌شود؛ query موکل فقط مقدار دقیق `CLIENT_VISIBLE` را برمی‌گرداند.
- موکل فقط اسناد فعال و قابل‌مشاهدهٔ پروندهٔ خودش را می‌بیند. موکل امکان upload، حذف، جایگزینی یا تغییر visibility ندارد.
- کنترل دسترسی سمت سرور و در سرویس‌هاست؛ هیچ فایل یا path مستقیمی از وب ارائه نمی‌شود.

## Trash

- بازیابی عادی تا ۳۰ روز تقویمی از `Soft Delete` مجاز است.
- پایان مهلت فقط بازیابی عادی را می‌بندد؛ به معنی مجوز Hard Delete خودکار، حذف DEK، پاک‌سازی backup یا حذف نسخه‌ها نیست.
- هیچ purge job یا endpoint حذف قطعی در این Phase ساخته نمی‌شود. سیاست Hard Delete همچنان نیازمند تصمیم مالک پروژه است.

## دریافت و اعتبارسنجی فایل

- فقط PDF، JPEG، PNG و DOCX با پسوندهای `.pdf`, `.jpg`, `.jpeg`, `.png`, `.docx` و سقف دقیق 104,857,600 بایت پذیرفته می‌شوند. GIF، DOCM، ZIP، SVG، HTML، اسکریپت، اجرایی و هر پسوند دیگری رد می‌شود. MIME ارسالی مرورگر مبنای تشخیص نیست؛ سرور از پسوند و امضا/ساختار پایهٔ فایل نوع را تعیین و mismatch را رد می‌کند.
- یک فایل با فیلد `file` به‌صورت streaming در مسیری تصادفی زیر `ARCHIVE_STORAGE_ROOT/staging/uploads` دریافت می‌شود. مسیر/نام فایل از ورودی مرورگر ساخته نمی‌شود؛ نام اصلی فقط metadata است. staging خصوصی و خارج از web/static root است و هنگام پایان یا interruption درخواست پاک می‌شود؛ فایل‌های ناقص با startup cleanup حذف می‌شوند. سپس محتوای بایت‌به‌بایت از سرویس رمزگذاری و versioning موجود عبور می‌کند.
- PDF: header، شکل پایهٔ `startxref` و xref target، `%%EOF` و نبود دادهٔ غیر whitespace بعد از آن بررسی می‌شود؛ وجود marker خام `/Encrypt` موجب رد فایل است. این آزمون‌ها PDF را parse نمی‌کنند و تضمین کشف همهٔ PDFهای رمزدار، ناقص یا خراب نیستند.
- JPEG فقط از نظر marker آغاز/پایان و PNG از نظر signature، IHDR پایه، ابعاد/CRC و IEND بررسی می‌شود؛ هیچ تصویر decode نمی‌شود.
- DOCX فقط از روی central directory محدود ZIP بررسی می‌شود: تعداد entry، عضوهای لازم، مسیر ناامن، encryption flag و نام‌های شناخته‌شدهٔ VBA. هیچ entry استخراج/decompress، XML parse، محتوا اجرا یا CRC بررسی نمی‌شود؛ ساختار کامل DOCX تضمین نمی‌شود.
- PDF رمزدار/خراب، DOCX رمزدار/نامعتبر و فایل ناسازگار تا جایی که این بررسی سبک تشخیص دهد رد می‌شوند؛ تشخیص کامل تضمین نشده است. هیچ sandbox، timeout/CPU/memory isolation، preview، conversion، OCR، استخراج متن یا malware scan وجود ندارد. این محدودیت پذیرفته‌شده در ADR-017 ثبت شده؛ ADR-016 سخت‌گیرانهٔ قبلی برای این مسیر superseded است.
- دانلود همچنان فقط با مجوز سمت سرور و از endpoint احراز‌شده انجام می‌شود؛ پاسخ attachment است، فایل زیر URL عمومی نیست، و دسترسی موکل از مسیر Document → Case → ClientProfile و فقط برای `CLIENT_VISIBLE` باقی می‌ماند. Client Upload همچنان غیرفعال است.

## موارد باز

- پردازش محتوایی فایل (preview، استخراج، OCR، conversion) خارج از محدوده است و برای افزودن آن تصمیم و ارزیابی ریسک جدا لازم است.
- حذف کلید قدیمی، پاک‌سازی فایل و Hard Delete در این Phase انجام نمی‌شود. `--backup-verified` مدرک backup نیست. حذف KEK فقط پس از اثبات بازیابی تمام فایل‌ها و backupهای وابسته بدون آن کلید و تأیید مستقل مجاز است. AES-KW فقط برای خواندن envelopeهای قدیمی و تبدیل آن‌ها به AES-256-GCM پشتیبانی می‌شود؛ نوشتن جدید با AES-KW انجام نمی‌شود.

## مسیرها و آزمون‌ها

- `/Panel/Cases/<uuid>/files/` metadata و visibility اسناد پرونده
- `/Panel/Cases/<uuid>/files/upload/` افزودن سند جدید برای وکیل
- `/Panel/Cases/documents/<uuid>/versions/upload/` افزودن نسخه برای وکیل
- `/Panel/Cases/trash/` سطل بازیابی؛ purge وجود ندارد
- `/Me/Cases/<uuid>/files/` فقط سندهای فعال `CLIENT_VISIBLE`
- آزمون‌های IDOR در endpoint واقعی و پاسخ 404 یکسان برای سند private/متعلق به موکل دیگر/ناموجود، download attachment و `nosniff`، default-private، ممیزی visibility، بازیابی 30روزه، allowlist و signature/MIME spoofing موجودند. مرز streaming دقیق 100 MiB و یک بایت بیشتر، interruption، multipart اضافه، درخواست بزرگ، الزام ورود/MFA/CSRF، پاک‌سازی شکست encryption/promotion و حفظ نسخهٔ جاری نیز آزموده می‌شوند. اعتبارسنجی سبک PDF/DOCX و عدم extraction/decode همچنان محدودیت‌های صریح آزمون و مستندات‌اند.
