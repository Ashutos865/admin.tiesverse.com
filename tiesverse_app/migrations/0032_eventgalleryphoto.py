import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('tiesverse_app', '0031_datastore_notify')]

    operations = [
        migrations.CreateModel(
            name='EventGalleryPhoto',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name='ID')),
                ('event_slug', models.SlugField(db_index=True, max_length=120)),
                ('asset_id', models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ('original_filename', models.CharField(max_length=255)),
                ('caption', models.CharField(blank=True, max_length=400)),
                ('alt_text', models.CharField(blank=True, max_length=400)),
                ('storage_backend', models.CharField(
                    choices=[('local', 'Local'), ('cloudinary', 'Cloudinary')], max_length=20)),
                ('image_key', models.CharField(max_length=500)),
                ('thumbnail_key', models.CharField(max_length=500)),
                ('image_url', models.URLField(blank=True, max_length=1000)),
                ('thumbnail_url', models.URLField(blank=True, max_length=1000)),
                ('width', models.PositiveIntegerField()),
                ('height', models.PositiveIntegerField()),
                ('original_bytes', models.PositiveBigIntegerField(default=0)),
                ('image_bytes', models.PositiveBigIntegerField(default=0)),
                ('thumbnail_bytes', models.PositiveBigIntegerField(default=0)),
                ('sort_order', models.PositiveIntegerField(db_index=True, default=0)),
                ('is_visible', models.BooleanField(db_index=True, default=True)),
                ('is_featured', models.BooleanField(db_index=True, default=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'db_table': 'event_gallery_photos',
                'ordering': ['sort_order', 'id'],
            },
        ),
        migrations.AddIndex(
            model_name='eventgalleryphoto',
            index=models.Index(fields=['event_slug', 'is_visible', 'sort_order'],
                               name='gallery_public_order'),
        ),
    ]
