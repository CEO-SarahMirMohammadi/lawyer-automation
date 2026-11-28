import os
import re
import struct
import zipfile
import zlib
from pathlib import PurePosixPath

from django.conf import settings


class InvalidDocument(Exception):
    pass


_PDF_WHITESPACE = b"\x00\t\n\f\r "
_ZIP_EOCD_SIGNATURE = b"PK\x05\x06"
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_ALLOWED_EXTENSIONS = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}


def _file_size(uploaded_file):
    try:
        original_position = uploaded_file.tell()
        uploaded_file.seek(0, os.SEEK_END)
        size = uploaded_file.tell()
        uploaded_file.seek(original_position)
    except (AttributeError, OSError) as error:
        raise InvalidDocument("فایل ورودی قابل‌خواندن نیست.") from error
    if size == 0:
        raise InvalidDocument("فایل خالی پذیرفته نمی‌شود.")
    if size > settings.ARCHIVE_MAX_UPLOAD_BYTES:
        raise InvalidDocument("اندازهٔ فایل از سقف 100 MiB بیشتر است.")
    return size


def _contains_bytes(uploaded_file, marker):
    uploaded_file.seek(0)
    overlap = b""
    try:
        while True:
            chunk = uploaded_file.read(64 * 1024)
            if not chunk:
                return False
            data = overlap + chunk
            if marker in data:
                return True
            overlap = data[-(len(marker) - 1) :]
    finally:
        uploaded_file.seek(0)


def _validate_pdf(uploaded_file, size):
    uploaded_file.seek(0)
    header = uploaded_file.read(min(size, 1024))
    if not re.search(rb"%PDF-[0-9]\.[0-9]", header):
        raise InvalidDocument("ساختار پایهٔ PDF معتبر نیست.")

    tail_size = min(size, 65_536)
    uploaded_file.seek(size - tail_size)
    tail = uploaded_file.read(tail_size)
    eof_index = tail.rfind(b"%%EOF")
    if eof_index < 0:
        raise InvalidDocument("پایان PDF پیدا نشد.")
    trailing = tail[eof_index + len(b"%%EOF") :]
    if any(byte not in _PDF_WHITESPACE for byte in trailing):
        raise InvalidDocument("دادهٔ اضافی پس از پایان PDF مجاز نیست.")

    startxref_matches = list(
        re.finditer(rb"startxref[\x00\t\n\f\r ]+([0-9]+)", tail[:eof_index])
    )
    if not startxref_matches:
        raise InvalidDocument("ساختار پایهٔ PDF ناقص است.")
    xref_offset = int(startxref_matches[-1].group(1))
    if xref_offset >= size:
        raise InvalidDocument("ساختار پایهٔ PDF ناقص است.")
    uploaded_file.seek(xref_offset)
    xref_data = uploaded_file.read(32).lstrip(_PDF_WHITESPACE)
    if not (
        xref_data.startswith(b"xref")
        or re.match(rb"[0-9]+\s+[0-9]+\s+obj\b", xref_data)
    ):
        raise InvalidDocument("ساختار پایهٔ PDF ناقص است.")
    if _contains_bytes(uploaded_file, b"/Encrypt"):
        raise InvalidDocument("PDFهای رمزگذاری‌شده یا دارای رمز عبور پذیرفته نمی‌شوند.")


def _find_zip_eocd(uploaded_file, size):
    tail_size = min(size, 65_557)
    uploaded_file.seek(size - tail_size)
    tail = uploaded_file.read(tail_size)
    position = tail.rfind(_ZIP_EOCD_SIGNATURE)
    while position >= 0:
        if position + 22 <= len(tail):
            (
                signature,
                disk_number,
                central_disk,
                entries_on_disk,
                total_entries,
                central_size,
                central_offset,
                comment_size,
            ) = struct.unpack_from("<4s4H2LH", tail, position)
            if (
                signature == _ZIP_EOCD_SIGNATURE
                and position + 22 + comment_size == len(tail)
            ):
                if disk_number or central_disk or entries_on_disk != total_entries:
                    raise InvalidDocument("فایل DOCX چندبخشی پشتیبانی نمی‌شود.")
                if (
                    total_entries == 0xFFFF
                    or central_size == 0xFFFFFFFF
                    or central_offset == 0xFFFFFFFF
                ):
                    raise InvalidDocument("ساختار ZIP64 در DOCX پشتیبانی نمی‌شود.")
                eocd_absolute = size - tail_size + position
                if (
                    total_entries > settings.ARCHIVE_MAX_DOCX_ENTRIES
                    or central_size
                    > settings.ARCHIVE_MAX_DOCX_CENTRAL_DIRECTORY_BYTES
                    or central_offset + central_size != eocd_absolute
                ):
                    raise InvalidDocument("فهرست DOCX خارج از محدودهٔ مجاز است.")
                return total_entries
        position = tail.rfind(_ZIP_EOCD_SIGNATURE, 0, position)
    raise InvalidDocument("پایان فایل DOCX معتبر نیست.")


def _validate_docx(uploaded_file, size):
    uploaded_file.seek(0)
    if uploaded_file.read(4) != b"PK\x03\x04":
        raise InvalidDocument("ساختار پایهٔ DOCX معتبر نیست.")
    expected_entries = _find_zip_eocd(uploaded_file, size)
    uploaded_file.seek(0)
    try:
        with zipfile.ZipFile(uploaded_file) as archive:
            entries = archive.infolist()
            if len(entries) != expected_entries:
                raise InvalidDocument("فهرست DOCX سازگار نیست.")
            if len({entry.filename for entry in entries}) != len(entries):
                raise InvalidDocument("نام تکراری در DOCX مجاز نیست.")
            names = set()
            for entry in entries:
                path = PurePosixPath(entry.filename.replace("\\", "/"))
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or entry.flag_bits & 0x41
                    or entry.file_size > settings.ARCHIVE_MAX_UPLOAD_BYTES
                    or entry.filename.lower().endswith("vbaproject.bin")
                ):
                    raise InvalidDocument("ساختار پایهٔ DOCX ناامن یا نامعتبر است.")
                names.add(entry.filename)
            if (
                "[Content_Types].xml" not in names
                or "word/document.xml" not in names
            ):
                raise InvalidDocument("ساختار پایهٔ DOCX کامل نیست.")
    except InvalidDocument:
        raise
    except (
        OSError,
        RuntimeError,
        EOFError,
        ValueError,
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
    ) as error:
        raise InvalidDocument("ساختار پایهٔ DOCX معتبر نیست.") from error
    finally:
        uploaded_file.seek(0)


def _validate_jpeg(uploaded_file, size):
    uploaded_file.seek(0)
    if uploaded_file.read(3) != b"\xff\xd8\xff":
        raise InvalidDocument("امضای پایهٔ JPEG معتبر نیست.")
    uploaded_file.seek(size - 2)
    if uploaded_file.read(2) != b"\xff\xd9":
        raise InvalidDocument("پایان پایهٔ JPEG معتبر نیست.")


def _validate_png(uploaded_file, size):
    if size < 45:
        raise InvalidDocument("ساختار پایهٔ PNG ناقص است.")
    uploaded_file.seek(0)
    header = uploaded_file.read(33)
    if (
        header[:8] != _PNG_SIGNATURE
        or header[8:12] != struct.pack(">I", 13)
        or header[12:16] != b"IHDR"
        or struct.unpack_from(">I", header, 16)[0] == 0
        or struct.unpack_from(">I", header, 20)[0] == 0
        or struct.unpack_from(">I", header, 29)[0]
        != zlib.crc32(header[12:29]) & 0xFFFFFFFF
    ):
        raise InvalidDocument("ساختار پایهٔ PNG معتبر نیست.")
    uploaded_file.seek(size - 12)
    footer = uploaded_file.read(12)
    if (
        footer[:4] != b"\x00\x00\x00\x00"
        or footer[4:8] != b"IEND"
        or struct.unpack_from(">I", footer, 8)[0]
        != zlib.crc32(footer[4:8]) & 0xFFFFFFFF
    ):
        raise InvalidDocument("پایان پایهٔ PNG معتبر نیست.")


def validate_upload(uploaded_file):
    raw_filename = (getattr(uploaded_file, "name", "") or "").replace("\\", "/")
    filename = os.path.basename(raw_filename)
    extension = os.path.splitext(filename)[1].lower()
    expected_mime = _ALLOWED_EXTENSIONS.get(extension)
    if expected_mime is None:
        raise InvalidDocument("این قالب فایل پشتیبانی نمی‌شود.")
    size = _file_size(uploaded_file)

    if extension == ".pdf":
        _validate_pdf(uploaded_file, size)
        detected_mime = "application/pdf"
    elif extension == ".docx":
        _validate_docx(uploaded_file, size)
        detected_mime = _ALLOWED_EXTENSIONS[extension]
    elif extension in {".jpg", ".jpeg"}:
        _validate_jpeg(uploaded_file, size)
        detected_mime = "image/jpeg"
    else:
        _validate_png(uploaded_file, size)
        detected_mime = "image/png"

    if detected_mime != expected_mime:
        raise InvalidDocument("پسوند و نوع واقعی فایل همخوان نیست.")
    return {
        "original_name": filename[:255],
        "file_size": size,
        "detected_mime": detected_mime,
    }
