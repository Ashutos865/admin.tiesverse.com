from django.db import migrations, models


OLD_TO_NEW = {
    'idea': 'writing',
    'scripting': 'writing',
    'design': 'designing',
    'review': 'editing',
    'scheduled': 'editing',
}


def migrate_stages(apps, schema_editor):
    ContentItem = apps.get_model('content_app', 'ContentItem')
    for old, new in OLD_TO_NEW.items():
        ContentItem.objects.using(schema_editor.connection.alias).filter(status=old).update(status=new)


def reverse_stages(apps, schema_editor):
    ContentItem = apps.get_model('content_app', 'ContentItem')
    for new, old in (
        ('writing', 'idea'),
        ('designing', 'design'),
        ('rejected', 'review'),
        ('reassigned', 'idea'),
    ):
        ContentItem.objects.using(schema_editor.connection.alias).filter(status=new).update(status=old)


class Migration(migrations.Migration):
    dependencies = [('content_app', '0015_social_automation_controls')]

    operations = [
        migrations.RunPython(migrate_stages, reverse_stages),
        migrations.AlterField(
            model_name='contentitem',
            name='status',
            field=models.CharField(
                choices=[
                    ('writing', 'Writing'),
                    ('editing', 'Editing'),
                    ('designing', 'Designing'),
                    ('published', 'Published'),
                    ('rejected', 'Rejected'),
                    ('reassigned', 'Reassigned'),
                ],
                db_index=True,
                default='writing',
                max_length=20,
            ),
        ),
    ]
