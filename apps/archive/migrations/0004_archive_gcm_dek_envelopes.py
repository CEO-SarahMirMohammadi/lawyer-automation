from django.db import migrations, models


LEGACY_AES_KW_VERSION = 1
AES_256_GCM_VERSION = 2


def _mark_existing_envelopes(apps, schema_editor):
    DocumentVersion = apps.get_model("archive", "DocumentVersion")
    versions = DocumentVersion.objects.using(schema_editor.connection.alias)
    versions.filter(wrapped_dek__isnull=False).update(
        key_wrap_version=LEGACY_AES_KW_VERSION,
    )
    versions.filter(wrapped_dek__isnull=True).update(key_wrap_version=None)


def _prevent_reverse_after_gcm_envelopes(apps, schema_editor):
    DocumentVersion = apps.get_model("archive", "DocumentVersion")
    versions = DocumentVersion.objects.using(schema_editor.connection.alias)
    if versions.filter(
        wrapped_dek__isnull=False,
        key_wrap_version=AES_256_GCM_VERSION,
    ).exists():
        raise RuntimeError(
            "AES-256-GCM Archive key envelopes require the paired database, "
            "ciphertext and keyring; restore a compatible backup to roll back."
        )


class Migration(migrations.Migration):

    dependencies = [
        ("archive", "0003_archive_encrypted_versions"),
    ]

    operations = [
        migrations.AddField(
            model_name="documentversion",
            name="key_wrap_version",
            field=models.PositiveSmallIntegerField(
                blank=True,
                null=True,
            ),
        ),
        migrations.RunPython(
            _mark_existing_envelopes,
            reverse_code=_prevent_reverse_after_gcm_envelopes,
        ),
    ]
