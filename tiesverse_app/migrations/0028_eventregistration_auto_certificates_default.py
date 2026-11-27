from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tiesverse_app', '0027_eventregistration_auto_certificates'),
    ]

    operations = [
        migrations.AlterField(
            model_name='eventregistration',
            name='auto_certificates',
            field=models.BooleanField(default=True),
        ),
    ]
