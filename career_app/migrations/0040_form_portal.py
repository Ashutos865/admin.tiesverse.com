"""form.tiesverse.com: ownership fields on Form + the two key tables.
Hand-written AddField/CreateModel so SQLite does cheap ALTERs."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('career_app', '0039_hrdepartment_lead_links'),
    ]

    operations = [
        migrations.AddField(
            model_name='form', name='owner_email',
            field=models.EmailField(blank=True, db_index=True, max_length=254),
        ),
        migrations.AddField(
            model_name='form', name='created_via',
            field=models.CharField(default='admin', max_length=10),
        ),
        migrations.CreateModel(
            name='FormPortalAccess',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name='ID')),
                ('email', models.EmailField(max_length=254, unique=True)),
                ('can_create', models.BooleanField(default=True)),
                ('is_active', models.BooleanField(default=True)),
                ('granted_by_name', models.CharField(blank=True, max_length=200)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={'db_table': 'form_portal_access'},
        ),
        migrations.CreateModel(
            name='FormShare',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name='ID')),
                ('email', models.EmailField(max_length=254)),
                ('can_edit', models.BooleanField(default=True)),
                ('created_by_email', models.EmailField(blank=True, max_length=254)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('form', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                           related_name='portal_shares',
                                           to='career_app.form')),
            ],
            options={'db_table': 'form_portal_shares',
                     'unique_together': {('form', 'email')}},
        ),
    ]
