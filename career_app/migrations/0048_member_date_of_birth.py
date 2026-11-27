from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('career_app', '0047_contentaccess'),
    ]

    operations = [
        migrations.AddField(
            model_name='onboardingsubmission',
            name='date_of_birth',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='selfsignup',
            name='date_of_birth',
            field=models.DateField(blank=True, null=True),
        ),
    ]
