from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name='ArticleAiUsage',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('user_id', models.PositiveIntegerField(db_index=True)),
                ('post_id', models.PositiveIntegerField(blank=True, db_index=True, null=True)),
                ('model', models.CharField(max_length=40)),
                ('prompt_tokens', models.PositiveIntegerField()),
                ('cached_prompt_tokens', models.PositiveIntegerField(default=0)),
                ('completion_tokens', models.PositiveIntegerField()),
                ('cost_rupees', models.DecimalField(decimal_places=6, max_digits=10)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={
                'db_table': 'article_ai_usage',
                'indexes': [models.Index(fields=['user_id', 'post_id', '-created_at'], name='article_ai_usage_user_post_idx')],
            },
        ),
    ]
