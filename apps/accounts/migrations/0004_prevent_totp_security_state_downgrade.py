from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0003_otprequestattempt_totpdevice_key_version_and_more"),
    ]

    operations = [
        migrations.RunPython(migrations.RunPython.noop, reverse_code=None),
    ]
