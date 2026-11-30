from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('accounts_app', '0031_portal_session')]

    operations = [
        migrations.AddField(
            model_name='userprofile', name='article_capabilities',
            field=models.JSONField(blank=True, default=None, null=True),
        ),
    ]
