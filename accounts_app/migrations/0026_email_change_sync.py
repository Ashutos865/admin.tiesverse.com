from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('accounts_app', '0025_pendingemailchange')]

    operations = [
        migrations.AddField(
            model_name='pendingemailchange', name='verified_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='pendingemailchange', name='next_password_hash',
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.AddField(
            model_name='pendingemailchange', name='wordpress_author_id',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='pendingemailchange', name='sync_claim_until',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='pendingemailchange', name='sync_error',
            field=models.CharField(blank=True, max_length=300),
        ),
    ]
