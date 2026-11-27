from django.db import migrations, models


def retire_old_sessions(apps, schema_editor):
    profile = apps.get_model('accounts_app', 'UserProfile')
    profile.objects.using(schema_editor.connection.alias).filter(active_portal_session='').update(
        active_portal_session='revoked:upgrade')


class Migration(migrations.Migration):
    dependencies = [('accounts_app', '0030_newsletterconsent')]

    operations = [
        migrations.AddField(
            model_name='userprofile', name='active_portal_session',
            field=models.CharField(blank=True, default='', max_length=64),
        ),
        migrations.AddField(
            model_name='userprofile', name='portal_last_activity_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(retire_old_sessions, migrations.RunPython.noop),
    ]
