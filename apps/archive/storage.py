import errno
import os
import shutil
import stat
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from apps.archive.crypto import ArchiveIntegrityError, decrypt_stream


class ArchiveStorageUnavailable(Exception):
    pass


def _root():
    configured = getattr(settings, "ARCHIVE_STORAGE_ROOT", None)
    if configured is None:
        raise ArchiveStorageUnavailable("Private Archive storage is unavailable.")
    root = Path(configured).expanduser().resolve()
    try:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name == "posix":
            os.chmod(root, 0o700)
    except OSError as error:
        raise ArchiveStorageUnavailable(
            "Private Archive storage is unavailable."
        ) from error
    if not root.is_dir():
        raise ArchiveStorageUnavailable("Private Archive storage is unavailable.")
    return root


def _ciphertext_path(storage_id):
    try:
        identifier = storage_id if isinstance(storage_id, uuid.UUID) else uuid.UUID(str(storage_id))
    except (ValueError, TypeError, AttributeError) as error:
        raise ArchiveStorageUnavailable("Archive storage reference is invalid.") from error
    return _root() / (identifier.hex + ".lawarc")


def _pending_path(storage_id):
    final_path = _ciphertext_path(storage_id)
    return final_path.with_name("." + final_path.stem + ".pending")


def write_ciphertext(storage_id, write_encrypted):
    root = _root()
    final_path = _ciphertext_path(storage_id)
    temporary_path = _pending_path(storage_id)
    try:
        descriptor = os.open(
            temporary_path,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )
    except FileExistsError as error:
        raise ArchiveStorageUnavailable(
            "Archive storage reference already has an unfinished write."
        ) from error
    try:
        with os.fdopen(descriptor, "wb") as output:
            os.chmod(temporary_path, 0o600)
            metadata = write_encrypted(output)
            output.flush()
            os.fsync(output.fileno())
        if final_path.exists():
            raise ArchiveStorageUnavailable("Archive storage reference already exists.")
        os.replace(temporary_path, final_path)
        if os.name == "posix":
            directory_fd = os.open(root, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        return metadata
    except Exception:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _open_regular_file(path):
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
        file_stat = os.fstat(descriptor)
        if not stat.S_ISREG(file_stat.st_mode):
            os.close(descriptor)
            raise ArchiveStorageUnavailable(
                "Archive storage object is unavailable."
            )
        return os.fdopen(descriptor, "rb")
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.ELOOP):
            raise ArchiveStorageUnavailable(
                "Archive storage object is unavailable."
            ) from error
        raise ArchiveStorageUnavailable(
            "Archive storage object is unavailable."
        ) from error


def open_ciphertext(storage_id):
    return _open_regular_file(_ciphertext_path(storage_id))


def ciphertext_exists(storage_id):
    return _ciphertext_path(storage_id).exists() or _pending_path(storage_id).exists()


def promote_pending_ciphertext(storage_id):
    final_path = _ciphertext_path(storage_id)
    pending_path = _pending_path(storage_id)
    try:
        if final_path.exists():
            return
        os.replace(pending_path, final_path)
    except OSError as error:
        raise ArchiveStorageUnavailable(
            "Archive pending content could not be finalized."
        ) from error


def _acquire_staging_lock(staging_root):
    lock_path = staging_root / ".decrypt.lock"
    try:
        descriptor = os.open(
            lock_path,
            os.O_CREAT | os.O_RDWR,
            0o600,
        )
        if os.name == "posix":
            os.chmod(lock_path, 0o600)
        if os.name == "nt":
            import msvcrt

            if os.fstat(descriptor).st_size == 0:
                os.write(descriptor, b"\x00")
            os.lseek(descriptor, 0, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return descriptor
    except (OSError, BlockingIOError) as error:
        if "descriptor" in locals():
            os.close(descriptor)
        raise ArchiveStorageUnavailable(
            "Archive download staging is busy."
        ) from error


def _release_staging_lock(descriptor):
    if os.name == "nt":
        import msvcrt

        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(descriptor, fcntl.LOCK_UN)
    os.close(descriptor)


def _staged_plaintext_size(staging_root):
    total = 0
    try:
        for entry in os.scandir(staging_root):
            if entry.name.endswith(".plain") and entry.is_file(follow_symlinks=False):
                total += entry.stat(follow_symlinks=False).st_size
    except OSError as error:
        raise ArchiveStorageUnavailable(
            "Archive download staging is unavailable."
        ) from error
    return total


def _remove_stale_plaintext(staging_root):
    try:
        for entry in os.scandir(staging_root):
            if (
                entry.name.startswith("verified-")
                and entry.name.endswith(".plain")
            ):
                os.unlink(entry.path)
    except OSError as error:
        raise ArchiveStorageUnavailable(
            "Stale Archive plaintext could not be removed."
        ) from error


@dataclass
class VerifiedPlaintext:
    path: Path
    lock_descriptor: int
    metadata: dict
    closed: bool = False

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.path.unlink(missing_ok=True)
        finally:
            _release_staging_lock(self.lock_descriptor)


def decrypt_to_staging(version, *, recover_pending=False):
    root = _root()
    staging_root = root / "staging"
    try:
        staging_root.mkdir(mode=0o700, exist_ok=True)
        if os.name == "posix":
            os.chmod(staging_root, 0o700)
    except OSError as error:
        raise ArchiveStorageUnavailable(
            "Archive download staging is unavailable."
        ) from error
    lock_descriptor = _acquire_staging_lock(staging_root)
    plain_path = None
    try:
        _remove_stale_plaintext(staging_root)
        quota = settings.ARCHIVE_STAGING_QUOTA_BYTES
        if _staged_plaintext_size(staging_root) + version.file_size > quota:
            raise ArchiveStorageUnavailable(
                "Archive download staging quota is exhausted."
            )
        if shutil.disk_usage(staging_root).free < version.file_size:
            raise ArchiveStorageUnavailable(
                "Archive download staging has insufficient free space."
            )
        descriptor, name = tempfile.mkstemp(
            prefix="verified-",
            suffix=".plain",
            dir=staging_root,
        )
        plain_path = Path(name)
        os.chmod(plain_path, 0o600)
        with os.fdopen(descriptor, "wb") as output:
            encrypted_path = _ciphertext_path(version.storage_id)
            pending_path = _pending_path(version.storage_id)
            use_pending = not encrypted_path.exists()
            if use_pending and not recover_pending:
                raise ArchiveStorageUnavailable(
                    "Archive storage object is unavailable."
                )
            if use_pending and not pending_path.exists():
                raise ArchiveStorageUnavailable(
                    "Archive storage object is unavailable."
                )
            with _open_regular_file(
                pending_path if use_pending else encrypted_path
            ) as encrypted:
                metadata = decrypt_stream(
                    encrypted,
                    output,
                    document_id=version.document_id,
                    version_id=version.pk,
                    wrapped_dek=version.wrapped_dek,
                    key_version=version.key_version,
                    key_wrap_version=version.key_wrap_version,
                    expected_size=version.file_size,
                    expected_sha256=version.sha256 or None,
                    original_name=version.original_name,
                    detected_mime=version.detected_mime,
                )
            output.flush()
            os.fsync(output.fileno())
        if recover_pending and use_pending:
            promote_pending_ciphertext(version.storage_id)
        return VerifiedPlaintext(plain_path, lock_descriptor, metadata)
    except Exception as error:
        if plain_path is not None:
            try:
                plain_path.unlink(missing_ok=True)
            except OSError:
                pass
        _release_staging_lock(lock_descriptor)
        if isinstance(error, (ArchiveStorageUnavailable, ArchiveIntegrityError)):
            raise
        raise ArchiveStorageUnavailable(
            "Archive content could not be verified."
        ) from error
