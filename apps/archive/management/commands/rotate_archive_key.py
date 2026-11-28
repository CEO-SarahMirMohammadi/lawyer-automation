from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.archive.crypto import (
    DEK_WRAP_AES_256_GCM,
    ArchiveIntegrityError,
    ArchiveKeyUnavailable,
    active_key_version,
    rewrap_data_key,
)
from apps.archive.models import DocumentVersion
from apps.archive.storage import ArchiveStorageUnavailable, decrypt_to_staging


class Command(BaseCommand):
    help = "Rewrap Archive DEKs with the active KEK version."

    def add_arguments(self, parser):
        parser.add_argument(
            "--backup-verified",
            action="store_true",
            help=(
                "Operator attestation only; the command cannot verify backup "
                "existence, integrity or restorability."
            ),
        )

    def handle(self, *args, **options):
        if not options["backup_verified"]:
            raise CommandError(
                "Create and restore-test a paired database/ciphertext/key backup, "
                "then pass --backup-verified. This flag is only an operator attestation."
            )

        target_version = active_key_version()
        if DocumentVersion.objects.filter(
            storage_state=DocumentVersion.StorageState.PENDING
        ).exists():
            raise CommandError(
                "Resolve pending Archive versions before key rotation."
            )
        if DocumentVersion.objects.filter(
            storage_state=DocumentVersion.StorageState.METADATA_ONLY,
            wrapped_dek__isnull=False,
        ).exists():
            raise CommandError(
                "A metadata-only Archive version has a key envelope; inspect it "
                "before key rotation."
            )

        verified = 0
        rewrapped = 0
        versions = DocumentVersion.objects.filter(
            storage_state=DocumentVersion.StorageState.READY
        ).order_by("pk")
        last_pk = None
        while True:
            batch_query = versions
            if last_pk is not None:
                batch_query = batch_query.filter(pk__gt=last_pk)
            version_ids = list(
                batch_query.values_list("pk", flat=True)[:100]
            )
            if not version_ids:
                break
            for version_id in version_ids:
                version = DocumentVersion.objects.get(pk=version_id)
                if (
                    version.key_version is None
                    or version.key_wrap_version is None
                    or version.wrapped_dek is None
                ):
                    raise CommandError(
                        "A ready Archive version has no key envelope; no key was removed."
                    )
                try:
                    plaintext = decrypt_to_staging(version)
                    plaintext.close()
                    if (
                        version.key_version != target_version
                        or version.key_wrap_version != DEK_WRAP_AES_256_GCM
                    ):
                        (
                            new_wrapped,
                            new_version,
                            _data_key,
                            new_wrap_version,
                        ) = rewrap_data_key(
                            version.wrapped_dek,
                            version.key_version,
                            target_version,
                            document_id=version.document_id,
                            version_id=version.pk,
                            key_wrap_version=version.key_wrap_version,
                        )
                        with transaction.atomic():
                            updated = DocumentVersion.objects.filter(
                                pk=version.pk,
                                key_version=version.key_version,
                                key_wrap_version=version.key_wrap_version,
                                wrapped_dek=version.wrapped_dek,
                                storage_state=DocumentVersion.StorageState.READY,
                            ).update(
                                wrapped_dek=new_wrapped,
                                key_version=new_version,
                                key_wrap_version=new_wrap_version,
                            )
                        if updated != 1:
                            raise CommandError(
                                "An Archive version changed during rotation; rerun after review."
                            )
                        rewrapped += 1
                    verified += 1
                except (
                    ArchiveIntegrityError,
                    ArchiveKeyUnavailable,
                    ArchiveStorageUnavailable,
                ) as error:
                    raise CommandError(
                        "Archive version verification failed; previous key material is required."
                    ) from error
            last_pk = version_ids[-1]

        remaining_old = DocumentVersion.objects.filter(
            wrapped_dek__isnull=False
        ).exclude(
            key_version=target_version,
            key_wrap_version=DEK_WRAP_AES_256_GCM,
        ).exists()
        if remaining_old:
            raise CommandError(
                "Some Archive versions still require an older KEK or envelope format; "
                "keep all required key material configured."
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Verified {verified} version(s); rewrapped {rewrapped} DEK(s). "
                "No key was removed. The backup flag was only an operator "
                "attestation; retain old KEKs until every dependent file and "
                "backup has been restore-tested and removal is independently approved."
            )
        )
