from django.db import models


class MeetingCreationApproval(models.Model):
    code_hash = models.CharField(max_length=64, primary_key=True)
    user_id = models.PositiveBigIntegerField()
    purpose = models.CharField(max_length=20, default='meet:create')
    state = models.CharField(max_length=43)
    challenge = models.CharField(max_length=43)
    draft_hash = models.CharField(max_length=64)
    credential_version = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'meet_creation_approvals'
