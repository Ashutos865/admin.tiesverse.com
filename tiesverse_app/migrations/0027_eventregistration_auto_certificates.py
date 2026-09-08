from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tiesverse_app', '0026_blogpost_author_photo_url'),
    ]

    operations = [
        migrations.AddField(
            model_name='eventregistration',
            name='auto_certificates',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='eventregistration',
            name='auto_certificates_audience',
            field=models.CharField(
                max_length=12, default='attended',
                choices=[('attended', 'Marked attended'), ('confirmed', 'Everyone confirmed')]),
        ),
        migrations.AddField(
            model_name='eventregistration',
            name='auto_certificates_delay_hours',
            field=models.PositiveSmallIntegerField(default=4),
        ),
        migrations.AddField(
            model_name='eventregistration',
            name='auto_certificates_sent_at',
            field=models.DateTimeField(null=True, blank=True),
        ),
        migrations.AddField(
            model_name='eventregistration',
            name='auto_certificates_note',
            field=models.CharField(max_length=300, blank=True),
        ),
    ]
