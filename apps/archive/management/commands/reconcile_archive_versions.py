from django.core.management.base import BaseCommand, CommandError

from apps.archive.crypto import ArchiveIntegrityError, ArchiveKeyUnavailable
from apps.archive.models import DocumentVersion
from apps.archive.services import reconcile_pending_version
from apps.archive.storage import ArchiveStorageUnavailable


class Command(BaseCommand):
    help = "Verify and finalize recoverable pending Archive versions."

    def handle(self, *args, **options):
        recovered = 0
        incomplete = 0
        pending = DocumentVersion.objects.filter(
            storage_state=DocumentVersion.StorageState.PENDING
        ).order_by("uploaded_at", "pk")
        for version in pending.iterator():
            try:
                if reconcile_pending_version(version):
                    recovered += 1
                else:
                    incomplete += 1
            except (
                ArchiveIntegrityError,
                ArchiveKeyUnavailable,
                ArchiveStorageUnavailable,
            ) as error:
                raise CommandError(
                    "Pending Archive content could not be verified; no version was exposed."
                ) from error

        self.stdout.write(
            self.style.SUCCESS(
                f"Recovered {recovered} pending version(s); "
                f"{incomplete} incomplete version(s) remain unchanged."
            )
        )
