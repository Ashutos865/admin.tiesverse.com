from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('content_app', '0011_social_publication_visibility')]

    operations = [
        migrations.AddField(model_name='socialpublication', name='upload_started_at',
                            field=models.DateTimeField(blank=True, null=True)),
    ]
