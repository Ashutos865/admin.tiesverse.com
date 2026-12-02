from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('career_app', '0050_eventaccess')]

    operations = [
        migrations.AddField(
            model_name='onboardingsubmission',
            name='certificate_delivery',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
