# ماژول ۵: Booking و Payments (نوبت‌دهی، پرداخت، تحلیل رزرو)  — پیشوندها: `book_`، `pay_`

> دو ماژول جدا: **Booking** (نوبت) و **Payments** (درگاه). Payments از «نوبت» چیزی نمی‌داند؛ فقط `ReferenceType/ReferenceId` مبهم دارد.

## هدف
وکیل بازه‌های مشاوره را تعریف می‌کند؛ موکل آنلاین رزرو و حق مشاوره را با زرین‌پال (حساب خود وکیل) می‌پردازد؛ تأیید و اعلان.

## داده (Booking)
- `book_templates`: روز هفته، شروع/پایان، مدت جلسه، قیمت (ریال)، حالت (`InPerson|Online`)، فعال
- `book_exceptions`: روز تعطیل/بازه‌ی حذف‌شده، یا بازه‌ی اضافه‌ی یک‌باره
- `book_appointments`: `ClientId`، `StartAt` (UTC)، `EndAt`، `Mode`، `Status` (`PendingPayment|Confirmed|Cancelled|Completed|NoShow`)، `HoldExpiresAt`، `AmountIRR`، **`Source`** (منبع رزرو)، `RescheduledCount`، `RiskScore` و `RiskReasons` (متن توضیح)، `Note`
- **قید یکتایی:** فهرست یکتای جزئی روی `StartAt` برای وضعیت‌های `PendingPayment` و `Confirmed` (رزرو دوتایی در سطح دیتابیس غیرممکن).
- `book_outbox`

## داده (Payments)
`pay_payments`: `ReferenceType`، `ReferenceId`، `AmountIRR` (عدد صحیح ریال)، `Authority` (یکتا)، `Status` (`Created|Redirected|Paid|Failed|Cancelled`)، `RefId`، `CardMasked`، `CreatedAt`، `PaidAt`، `RawStatus` (کد پاسخ درگاه)

## جریان رزرو و پرداخت
1. موکل (با ورود) بازه‌ی خالی را انتخاب می‌کند. در یک **تراکنش**: ساخت `Appointment(PendingPayment)` با `HoldExpiresAt = اکنون + ۱۵ دقیقه`. اگر بازه گرفته شده بود، خطای دوستانه.
2. `Payments.StartPayment(amount از دیتابیس/قالب، reference)` ← درخواست `Authority` از زرین‌پال ← هدایت به درگاه.
3. بازگشت (`CallbackUrl`) با `Authority` و `Status`. **verify فقط سمت سرور** با مرچنت‌کد وکیل.
4. موفق: در یک تراکنش `Payment=Paid` و رویداد `PaymentVerified` ← Booking نوبت را `Confirmed` می‌کند و `AppointmentConfirmed` می‌دهد (اعلان).
5. ناموفق/انصراف: `Payment=Failed|Cancelled`، بازه تا پایان مهلت نگه‌داشت یا آزاد می‌شود.
6. `HoldReleaseJob`: نوبت‌های `PendingPayment` منقضی‌شده را `Cancelled` می‌کند.
- **Idempotent:** callback یا verify تکراری اثر دوباره ندارد (`Authority` یکتا و بررسی وضعیت).
- **مبلغ هرگز از کلاینت** پذیرفته نمی‌شود. تمام مبلغ‌ها ریال (عدد صحیح)؛ نمایش تومان فقط در UI.
- **آدرس‌ها و قالب API زرین‌پال را از مستندات رسمی بخوان، از حافظه ننویس.** پشت `IPaymentGateway` بگذار تا درگاه عوض‌شدنی باشد.
- **لغو و بازگشت وجه:** در فاز ۱ بازگشت وجه **دستی** (از پنل زرین‌پال) توسط وکیل است. برنامه نوبت را `Cancelled` و پرداخت را با یادداشت «نیاز به بازگشت وجه» علامت می‌زند. سیاست لغو در `SiteProfile` (متن).
- **پس از جلسه:** وکیل وضعیت را `Completed` یا `NoShow` ثبت می‌کند.

## منبع رزرو (از M4 ذخیره شود)
هر رزرو `Source` دارد: صفحه یا محتوای منتهی‌کننده، مثلاً `home`، `fees`، `news` (در صورت وجود)، `article:<slug>`، `direct`، `unknown`. روش: پارامتر `?src=` در لینک‌های دکمه‌ی رزرو و یک کوکی نشست first-party (بدون ردیاب شخص ثالث). ذخیره فقط برچسب منبع است، نه تاریخچه‌ی کامل مرور.

## تحلیل رزرو (M11)
- **گزارش:** تعداد رزرو به تفکیک منبع و ماه، نرخ تبدیل (در صورت داشتن بازدید)، **نرخ غیبت** (`NoShow / (Completed + NoShow)`) با تعداد نمونه.
- **نوبت پرخطر (قواعد ساده، نه ML، قابل‌تنظیم و توضیح‌دار):** مثلاً سابقه‌ی غیبت ≥ ۱؛ فاصله‌ی رزرو تا نوبت > N روز؛ لغو/جابه‌جایی قبلی. به هر قاعده نمره و **دلیل** نوشته شود (`RiskReasons`). آستانه‌ها در تنظیمات.
- **یادآوری اضافه** برای پرخطر (مثلاً ۱ روز قبل و ۲ ساعت قبل)، ارسال از Notifications.
- با داده‌ی کم، همیشه «تعداد نمونه» و هشدار «داده کم است».

## Contracts
`IBookingQueries`، `IBookingCommands`، `ICalendarSource`، `IDashboardSource`؛ `Payments.Contracts`: `IPaymentCommands`، `IPaymentQueries`؛ رویدادها: `AppointmentConfirmed`، `AppointmentCancelled`، `PaymentVerified`.

## صفحه‌ها
`/Public/Booking` (انتخاب بازه)، `/Me/Appointments`، `/Panel/Booking` (بازه‌ها، رزروها)، `/Payments/Callback`، `/Panel/Reports/Booking`.

## تست
رزرو هم‌زمان؛ انقضای نگه‌داشت؛ verify تکراری و callback جعلی؛ مبلغ دست‌کاری‌شده در فرم؛ پرداخت موفق → تأیید؛ قید یکتایی دیتابیس؛ مرز ساعت `Asia/Tehran`؛ موکل A نوبت B را نمی‌بیند؛ منبع رزرو ذخیره می‌شود؛ قواعد ریسک و دلیل.

## خارج از محدوده
بازگشت وجه خودکار، تقسیم پرداخت، چند درگاه هم‌زمان، پیوند خودکار با Google Meet/Zoom.
