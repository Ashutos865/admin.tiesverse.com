from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('tiesverse_app', '0034_certificate_review')]

    operations = [
        migrations.AddField('event', 'created_by_email', models.EmailField(blank=True, max_length=254)),
        migrations.AddField('event', 'public_faqs', models.JSONField(blank=True, default=list)),
        migrations.AddField('event', 'interesting_facts', models.JSONField(blank=True, default=list)),
        migrations.AddField('eventregistration', 'created_by_email', models.EmailField(blank=True, max_length=254)),
        migrations.AddField('eventregistration', 'public_faqs', models.JSONField(blank=True, default=list)),
        migrations.AddField('eventregistration', 'interesting_facts', models.JSONField(blank=True, default=list)),
    ]
