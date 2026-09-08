from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tiesverse_app', '0028_eventregistration_auto_certificates_default'),
    ]

    operations = [
        migrations.AddField(
            model_name='eventregistration',
            name='auto_certificates_attachments',
            field=models.JSONField(default=list, blank=True),
        ),
        migrations.AddField(
            model_name='eventregistration',
            name='reminders_paused',
            field=models.BooleanField(default=False),
        ),
    ]
