"""Leadership by link, not by spelling (access audit, gap R1).

Hand-written: AddField only, so SQLite does a cheap ALTER instead of a table
rebuild, and nothing about the existing text fields changes.
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('career_app', '0038_formresponse_referrer_formresponse_utm_campaign_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='hrdepartment',
            name='lead',
            field=models.ForeignKey(blank=True, db_constraint=False, null=True,
                                    on_delete=django.db.models.deletion.SET_NULL,
                                    related_name='+', to='career_app.onboardingsubmission'),
        ),
        migrations.AddField(
            model_name='hrdepartment',
            name='co_lead',
            field=models.ForeignKey(blank=True, db_constraint=False, null=True,
                                    on_delete=django.db.models.deletion.SET_NULL,
                                    related_name='+', to='career_app.onboardingsubmission'),
        ),
    ]
