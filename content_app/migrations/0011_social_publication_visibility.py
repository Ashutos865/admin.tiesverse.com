from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('content_app', '0010_social_publication_launch_state')]

    operations = [
        migrations.AddField(model_name='socialpublication', name='youtube_privacy',
                            field=models.CharField(choices=[
                                ('private', 'Private'), ('unlisted', 'Unlisted'),
                                ('public', 'Public')], default='private', max_length=8)),
        migrations.AddField(model_name='socialpublication', name='made_for_kids',
                            field=models.BooleanField(default=False)),
        migrations.AlterField(model_name='socialpublication', name='status',
                              field=models.CharField(choices=[
                                  ('review', 'Needs review'), ('approved', 'Approved'),
                                  ('processing', 'Processing'),
                                  ('uploaded_private', 'Uploaded privately'),
                                  ('uploaded_unlisted', 'Uploaded unlisted'),
                                  ('published', 'Published'), ('failed', 'Needs attention'),
                                  ('skipped', 'Skipped')], db_index=True,
                                  default='review', max_length=20)),
    ]
