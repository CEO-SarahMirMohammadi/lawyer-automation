import hmac

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import TotpDevice
from apps.accounts.security import (
    active_key_version,
    decrypt_totp_secret,
    encrypt_totp_secret,
)


class Command(BaseCommand):
    help = "Re-encrypt TOTP secrets with the active key version."

    def add_arguments(self, parser):
        parser.add_argument(
            "--backup-verified",
            action="store_true",
            help=(
                "Operator attestation that a paired database/key backup was "
                "created and restore-tested; the command cannot verify backups."
            ),
        )

    def handle(self, *args, **options):
        if not options["backup_verified"]:
            raise CommandError(
                "Create and restore-test an offline database/key backup, then "
                "pass --backup-verified. This flag is an operator attestation."
            )

        target_version = active_key_version()
        rotated = 0
        verified = 0
        with transaction.atomic():
            devices = TotpDevice.objects.select_for_update().order_by("pk")
            for device in devices:
                old_secret = decrypt_totp_secret(
                    device.encrypted_secret,
                    device.user_id,
                    device.key_version,
                )
                if device.key_version == target_version:
                    verified += 1
                    continue

                new_ciphertext, new_version = encrypt_totp_secret(
                    old_secret,
                    device.user_id,
                    target_version,
                )
                check_secret = decrypt_totp_secret(
                    new_ciphertext,
                    device.user_id,
                    new_version,
                )
                if not hmac.compare_digest(old_secret, check_secret):
                    raise CommandError(
                        "TOTP re-encryption verification failed; transaction rolled back."
                    )

                updated = TotpDevice.objects.filter(
                    pk=device.pk,
                    key_version=device.key_version,
                    encrypted_secret=device.encrypted_secret,
                ).update(
                    encrypted_secret=new_ciphertext,
                    key_version=new_version,
                    updated_at=timezone.now(),
                )
                if updated != 1:
                    raise CommandError(
                        "A TOTP device changed during rotation; transaction rolled back."
                    )
                rotated += 1

            remaining_old_versions = TotpDevice.objects.exclude(
                key_version=target_version
            ).exists()
            if remaining_old_versions:
                raise CommandError(
                    "Not all TOTP devices use the active key; transaction rolled back."
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"Verified {verified} existing and rotated {rotated} TOTP device(s). "
                "Keep previous keys configured until a post-rotation backup is verified."
            )
        )
