from django.db import models


class ArticleAiUsage(models.Model):
    """Token-only accounting for an editor's on-demand article review."""

    user_id = models.PositiveIntegerField(db_index=True)
    post_id = models.PositiveIntegerField(null=True, blank=True, db_index=True)
    model = models.CharField(max_length=40)
    prompt_tokens = models.PositiveIntegerField()
    cached_prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField()
    cost_rupees = models.DecimalField(max_digits=10, decimal_places=6)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'article_ai_usage'
        indexes = [models.Index(fields=['user_id', 'post_id', '-created_at'], name='article_ai_usage_user_post_idx')]
