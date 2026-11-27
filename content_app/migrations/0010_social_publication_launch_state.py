from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('content_app', '0009_socialpublication')]

    operations = [
        migrations.RemoveField(model_name='socialpublication', name='media_items'),
        migrations.AlterField(
            model_name='socialpublication', name='status',
            field=models.CharField(choices=[
                ('review', 'Needs review'), ('approved', 'Approved'),
                ('processing', 'Processing'), ('uploaded_private', 'Uploaded privately'),
                ('published', 'Published'), ('failed', 'Needs attention'),
                ('skipped', 'Skipped'),
            ], db_index=True, default='review', max_length=20),
        ),
    ]
