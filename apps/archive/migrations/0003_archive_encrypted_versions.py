import django.db.models.deletion
from django.db import migrations, models


def _prevent_reverse_after_encrypted_content(apps, schema_editor):
    Document = apps.get_model("archive", "Document")
    DocumentVersion = apps.get_model("archive", "DocumentVersion")
    if (
        DocumentVersion.objects.exclude(storage_state="metadata_only").exists()
        or DocumentVersion.objects.filter(wrapped_dek__isnull=False).exists()
        or Document.objects.filter(current_version__isnull=False).exists()
    ):
        raise RuntimeError(
            "Archive encrypted-version state requires a paired database and "
            "ciphertext restore; this migration cannot be reversed safely."
        )


class Migration(migrations.Migration):

    dependencies = [
        ("archive", "0002_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="documentversion",
            name="wrapped_dek",
            field=models.BinaryField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name="documentversion",
            name="storage_state",
            field=models.CharField(
                choices=[
                    ("metadata_only", "فقط فراداده"),
                    ("pending", "در انتظار ذخیره"),
                    ("ready", "آماده"),
                ],
                default="metadata_only",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="document",
            name="current_version",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="archive.documentversion",
            ),
        ),
        migrations.AlterField(
            model_name="accessaudit",
            name="action",
            field=models.CharField(
                choices=[
                    ("view", "مشاهده"),
                    ("download", "دریافت"),
                    ("uploaded", "بارگذاری"),
                    ("visibility_changed", "تغییر سطح دسترسی"),
                    ("trashed", "انتقال به سطل زباله"),
                    ("restored", "بازیابی"),
                    ("version_restored", "بازیابی نسخه"),
                ],
                max_length=24,
            ),
        ),
        migrations.RunPython(
            migrations.RunPython.noop,
            reverse_code=_prevent_reverse_after_encrypted_content,
        ),
    ]
