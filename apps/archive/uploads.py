import errno
import os
import time
import uuid
from pathlib import Path

from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.core.files.uploadhandler import FileUploadHandler, StopUpload

from apps.archive.storage import ArchiveStorageUnavailable


_UPLOAD_PREFIX = ".archive-upload-"


def _upload_root():
    configured = getattr(settings, "ARCHIVE_STORAGE_ROOT", None)
    if configured is None:
        raise ArchiveStorageUnavailable("Private Archive staging is unavailable.")
    storage_root = Path(configured).expanduser().resolve()
    staging_root = storage_root / "staging"
    root = staging_root / "uploads"
    try:
        storage_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        for directory in (staging_root, root):
            directory.mkdir(exist_ok=True, mode=0o700)
        if os.name == "posix":
            for directory in (storage_root, staging_root, root):
                os.chmod(directory, 0o700)
    except OSError as error:
        raise ArchiveStorageUnavailable(
            "Private Archive staging is unavailable."
        ) from error
    if not root.is_dir():
        raise ArchiveStorageUnavailable("Private Archive staging is unavailable.")
    return root


def _lock_descriptor(descriptor, *, blocking):
    if os.name == "nt":
        import msvcrt

        if os.fstat(descriptor).st_size == 0:
            os.write(descriptor, b"\x00")
        os.lseek(descriptor, 0, os.SEEK_SET)
        mode = msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK
        msvcrt.locking(descriptor, mode, 1)
    else:
        import fcntl

        mode = fcntl.LOCK_EX
        if not blocking:
            mode |= fcntl.LOCK_NB
        fcntl.flock(descriptor, mode)


def _unlock_descriptor(descriptor):
    if os.name == "nt":
        import msvcrt

        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(descriptor, fcntl.LOCK_UN)


def _lock_paths(upload_path):
    return upload_path.with_suffix(".lock")


def _try_lock(path):
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as error:
        raise ArchiveStorageUnavailable(
            "Private Archive staging lock is unavailable."
        ) from error
    if os.name == "posix":
        try:
            os.chmod(path, 0o600)
        except OSError as error:
            os.close(descriptor)
            raise ArchiveStorageUnavailable(
                "Private Archive staging lock is unavailable."
            ) from error
    try:
        _lock_descriptor(descriptor, blocking=False)
        return descriptor
    except (OSError, BlockingIOError) as error:
        os.close(descriptor)
        if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            return None
        raise ArchiveStorageUnavailable(
            "Private Archive staging lock is unavailable."
        ) from error


def cleanup_incomplete_uploads():
    root = _upload_root()
    try:
        entries = list(os.scandir(root))
    except OSError as error:
        raise ArchiveStorageUnavailable(
            "Private Archive staging could not be inspected."
        ) from error

    for entry in entries:
        if not entry.name.startswith(_UPLOAD_PREFIX):
            continue
        path = Path(entry.path)
        if entry.name.endswith(".upload"):
            lock_path = _lock_paths(path)
            descriptor = _try_lock(lock_path)
            if descriptor is None:
                continue
            try:
                path.unlink(missing_ok=True)
            except OSError as error:
                raise ArchiveStorageUnavailable(
                    "An interrupted Archive upload could not be removed."
                ) from error
            finally:
                try:
                    _unlock_descriptor(descriptor)
                finally:
                    os.close(descriptor)
            try:
                lock_path.unlink(missing_ok=True)
            except OSError as error:
                raise ArchiveStorageUnavailable(
                    "An interrupted Archive upload lock could not be removed."
                ) from error
        elif entry.name.endswith(".lock"):
            upload_path = path.with_suffix(".upload")
            if upload_path.exists():
                continue
            try:
                if time.time() - entry.stat(follow_symlinks=False).st_mtime < 3600:
                    continue
            except OSError as error:
                raise ArchiveStorageUnavailable(
                    "An interrupted Archive upload lock could not be inspected."
                ) from error
            descriptor = _try_lock(path)
            if descriptor is None:
                continue
            try:
                _unlock_descriptor(descriptor)
            finally:
                os.close(descriptor)
            try:
                path.unlink(missing_ok=True)
            except OSError as error:
                raise ArchiveStorageUnavailable(
                    "An interrupted Archive upload lock could not be removed."
                ) from error


class PrivateArchiveUploadedFile(UploadedFile):
    def __init__(self, file, *, name, content_type, size, charset, content_type_extra,
                 path, lock_descriptor):
        super().__init__(
            file,
            name,
            content_type,
            size,
            charset,
            content_type_extra,
        )
        self._archive_path = path
        self._archive_lock_path = _lock_paths(path)
        self._archive_lock_descriptor = lock_descriptor
        self._archive_closed = False

    def close(self):
        if self._archive_closed:
            return
        self._archive_closed = True
        try:
            super().close()
        finally:
            try:
                self._archive_path.unlink(missing_ok=True)
            finally:
                try:
                    _unlock_descriptor(self._archive_lock_descriptor)
                finally:
                    try:
                        os.close(self._archive_lock_descriptor)
                    finally:
                        self._archive_lock_path.unlink(missing_ok=True)


class PrivateArchiveUploadHandler(FileUploadHandler):
    def __init__(self, request=None):
        super().__init__(request)
        path = request.path_info if request is not None else ""
        self._is_archive_upload = path.startswith("/Panel/Cases/") and (
            path.endswith("/files/upload/")
            or path.endswith("/versions/upload/")
        )
        user = getattr(request, "user", None)
        session = getattr(request, "session", {})
        self._active = self._is_archive_upload and bool(
            user
            and user.is_authenticated
            and session.get("lawyer_mfa_user_id") == str(user.pk)
        )
        self._received = 0
        self._file = None
        self._path = None
        self._lock_descriptor = None
        self._files_seen = 0

    def _abort(self, reason):
        self.request.archive_upload_error = reason
        self._discard_current()
        raise StopUpload(connection_reset=False)

    def _discard_current(self):
        file_object, self._file = self._file, None
        path, self._path = self._path, None
        lock_descriptor, self._lock_descriptor = self._lock_descriptor, None
        lock_path = _lock_paths(path) if path is not None else None
        try:
            if file_object is not None:
                file_object.close()
        finally:
            try:
                if path is not None:
                    path.unlink(missing_ok=True)
            finally:
                if lock_descriptor is not None:
                    try:
                        _unlock_descriptor(lock_descriptor)
                    finally:
                        try:
                            os.close(lock_descriptor)
                        finally:
                            if lock_path is not None:
                                lock_path.unlink(missing_ok=True)

    def new_file(self, field_name, file_name, content_type, content_length,
                 charset=None, content_type_extra=None):
        super().new_file(
            field_name,
            file_name,
            content_type,
            content_length,
            charset,
            content_type_extra,
        )
        if self._is_archive_upload and not self._active:
            self._abort("upload_authentication_required")
        if not self._active:
            return
        self._files_seen += 1
        if self._files_seen != 1 or field_name != "file":
            self._abort("invalid_upload_fields")
        if content_length is not None and content_length > settings.ARCHIVE_MAX_UPLOAD_BYTES:
            self._abort("upload_too_large")
        try:
            root = _upload_root()
            name = _UPLOAD_PREFIX + uuid.uuid4().hex
            upload_path = root / (name + ".upload")
            lock_path = _lock_paths(upload_path)
            lock_descriptor = os.open(
                lock_path,
                os.O_CREAT | os.O_EXCL | os.O_RDWR,
                0o600,
            )
            self._path = upload_path
            self._lock_descriptor = lock_descriptor
            if os.name == "posix":
                os.chmod(lock_path, 0o600)
            _lock_descriptor(self._lock_descriptor, blocking=True)
            descriptor = os.open(
                self._path,
                os.O_CREAT | os.O_EXCL | os.O_RDWR,
                0o600,
            )
            if os.name == "posix":
                os.chmod(self._path, 0o600)
            self._file = os.fdopen(descriptor, "w+b")
        except (OSError, ArchiveStorageUnavailable) as error:
            self.request.archive_upload_error = "storage_unavailable"
            self._discard_current()
            raise StopUpload(connection_reset=False) from error

    def receive_data_chunk(self, raw_data, start):
        if not self._active:
            return raw_data
        next_size = self._received + len(raw_data)
        if next_size > settings.ARCHIVE_MAX_UPLOAD_BYTES:
            self._abort("upload_too_large")
        if self._file is None:
            self._abort("storage_unavailable")
        try:
            self._file.write(raw_data)
        except OSError as error:
            self.request.archive_upload_error = "storage_unavailable"
            self._discard_current()
            raise StopUpload(connection_reset=False) from error
        self._received = next_size
        return None

    def file_complete(self, file_size):
        if not self._active:
            return None
        if self._file is None or self._path is None or self._lock_descriptor is None:
            self._abort("storage_unavailable")
        try:
            self._file.flush()
            self._file.seek(0)
        except OSError as error:
            self.request.archive_upload_error = "storage_unavailable"
            self._discard_current()
            raise StopUpload(connection_reset=False) from error
        uploaded_file = PrivateArchiveUploadedFile(
            self._file,
            name=self.file_name,
            content_type=self.content_type,
            size=self._received,
            charset=self.charset,
            content_type_extra=self.content_type_extra,
            path=self._path,
            lock_descriptor=self._lock_descriptor,
        )
        self._file = None
        self._path = None
        self._lock_descriptor = None
        return uploaded_file

    def upload_interrupted(self):
        self.request.archive_upload_error = getattr(
            self.request,
            "archive_upload_error",
            "upload_interrupted",
        )
        self._discard_current()
