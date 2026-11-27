from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('tiesverse_app', '0032_eventgalleryphoto')]

    operations = [
        migrations.AddField(
            model_name='eventregistration', name='recovery_discount_inr',
            field=models.PositiveIntegerField(default=0, help_text='Optional INR discount offered once after an unpaid checkout is four hours old.'),
        ),
    ]
