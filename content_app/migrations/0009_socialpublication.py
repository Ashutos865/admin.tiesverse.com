from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('content_app', '0008_notificationtone'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='SocialPublication',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('instagram_account_id', models.CharField(max_length=100)),
                ('instagram_media_id', models.CharField(max_length=100)),
                ('youtube_channel_id', models.CharField(max_length=100)),
                ('instagram_url', models.URLField(blank=True, max_length=1000)),
                ('media_type', models.CharField(max_length=32)),
                ('media_items', models.JSONField(default=list)),
                ('instagram_caption', models.TextField(blank=True)),
                ('source_timestamp', models.DateTimeField(blank=True, null=True)),
                ('youtube_title', models.CharField(max_length=100)),
                ('youtube_description', models.TextField(blank=True)),
                ('keep_original_audio', models.BooleanField(default=False)),
                ('rights_confirmed', models.BooleanField(default=False)),
                ('status', models.CharField(choices=[
                    ('review', 'Needs review'), ('approved', 'Approved'),
                    ('processing', 'Processing'), ('uploaded_private', 'Uploaded privately'),
                    ('failed', 'Needs attention'), ('skipped', 'Skipped'),
                ], db_index=True, default='review', max_length=20)),
                ('youtube_video_id', models.CharField(blank=True, max_length=100)),
                ('upload_started', models.BooleanField(default=False)),
                ('error', models.CharField(blank=True, max_length=500)),
                ('attempts', models.PositiveSmallIntegerField(default=0)),
                ('claimed_at', models.DateTimeField(blank=True, null=True)),
                ('approved_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('approved_by_admin', models.ForeignKey(blank=True, db_constraint=False,
                    null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='+', to=settings.AUTH_USER_MODEL)),
                ('content_item', models.ForeignKey(blank=True, null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='social_publications', to='content_app.contentitem')),
            ],
            options={
                'db_table': 'content_social_publications',
                'ordering': ['-created_at'],
                'indexes': [models.Index(fields=['status', 'created_at'], name='content_soc_status_50e66c_idx')],
                'constraints': [models.UniqueConstraint(
                    fields=('instagram_account_id', 'instagram_media_id', 'youtube_channel_id'),
                    name='unique_social_destination')],
            },
        ),
    ]
