from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('career_app', '0041_form_response_interview'),
    ]

    operations = [
        migrations.AddField(model_name='onboardingsubmission', name='probation_days',
                            field=models.PositiveSmallIntegerField(default=15)),
        migrations.AddField(model_name='onboardingsubmission', name='probation_ends_on',
                            field=models.DateField(null=True, blank=True)),
        migrations.AddField(model_name='onboardingsubmission', name='probation_status',
                            field=models.CharField(max_length=16, blank=True, default='')),
        migrations.AddField(model_name='onboardingsubmission', name='probation_lead_notified_at',
                            field=models.DateTimeField(null=True, blank=True)),
        migrations.AddField(model_name='onboardingsubmission', name='probation_escalated_at',
                            field=models.DateTimeField(null=True, blank=True)),
        migrations.AddField(model_name='onboardingsubmission', name='internship_term_days',
                            field=models.PositiveSmallIntegerField(null=True, blank=True)),
        migrations.AddField(model_name='onboardingsubmission', name='internship_ends_on',
                            field=models.DateField(null=True, blank=True)),
        migrations.AddField(model_name='onboardingsubmission', name='internship_status',
                            field=models.CharField(max_length=16, blank=True, default='')),
        migrations.AddField(model_name='onboardingsubmission', name='internship_lead_notified_at',
                            field=models.DateTimeField(null=True, blank=True)),
        migrations.AddField(model_name='onboardingsubmission', name='internship_escalated_at',
                            field=models.DateTimeField(null=True, blank=True)),
        migrations.AlterField(
            model_name='documentauditlog', name='doc_type',
            field=models.CharField(max_length=30, choices=[
                ('offer_letter', 'Offer Letter'), ('internship_cert', 'Internship Certificate'),
                ('lor', 'Letter of Recommendation'), ('noc', 'No Objection Certificate'),
                ('crew_id', 'Crew ID'), ('identity_class', 'Identity Class'),
                ('account_status', 'Account Status'), ('tenure', 'Probation / Internship')]),
        ),
    ]
