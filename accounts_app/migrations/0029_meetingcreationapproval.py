from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('accounts_app', '0028_preserve_existing_content_writers')]
    operations = [migrations.CreateModel(
        name='MeetingCreationApproval',
        fields=[
            ('code_hash', models.CharField(max_length=64, primary_key=True, serialize=False)),
            ('user_id', models.PositiveBigIntegerField()),
            ('purpose', models.CharField(default='meet:create', max_length=20)),
            ('state', models.CharField(max_length=43)),
            ('challenge', models.CharField(max_length=43)),
            ('draft_hash', models.CharField(max_length=64)),
            ('credential_version', models.CharField(max_length=64)),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('expires_at', models.DateTimeField(db_index=True)),
            ('used_at', models.DateTimeField(blank=True, null=True)),
        ], options={'db_table': 'meet_creation_approvals'},
    )]
