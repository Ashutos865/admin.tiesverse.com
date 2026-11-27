from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('tiesverse_app', '0033_eventregistration_recovery_discount')]

    operations = [
        migrations.AlterField('eventregistration', 'auto_certificates', models.BooleanField(default=False)),
        migrations.AddField('eventregistration', 'certificate_wording', models.JSONField(default=dict, blank=True)),
        migrations.AddField('eventregistration', 'certificate_review_fingerprint', models.CharField(max_length=64, blank=True)),
        migrations.AddField('eventregistration', 'certificate_reviewed_at', models.DateTimeField(null=True, blank=True)),
        migrations.AddField('eventregistration', 'certificate_reviewed_by', models.CharField(max_length=200, blank=True)),
    ]
