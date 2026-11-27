from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('accounts_app', '0029_meetingcreationapproval')]

    operations = [migrations.CreateModel(
        name='NewsletterConsent',
        fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('notice_version', models.CharField(max_length=50)),
            ('source_page', models.CharField(blank=True, max_length=300)),
            ('recorded_at', models.DateTimeField(auto_now_add=True)),
            ('contact', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                          related_name='newsletter_consents', to='accounts_app.mailcontact')),
        ],
        options={'db_table': 'newsletter_consents', 'ordering': ['-recorded_at', '-id']},
    )]
