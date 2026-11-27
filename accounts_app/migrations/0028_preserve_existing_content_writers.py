from django.conf import settings
from django.db import connections, migrations


def grant_existing_writers(apps, schema_editor):
    if schema_editor.connection.alias != 'default':
        return
    if 'member_accounts' not in connections['turso_db'].introspection.table_names():
        return
    User = apps.get_model(*settings.AUTH_USER_MODEL.split('.'))
    MemberAccount = apps.get_model('career_app', 'MemberAccount')
    Submission = apps.get_model('career_app', 'OnboardingSubmission')
    Permission = apps.get_model('auth', 'Permission')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    db = schema_editor.connection.alias
    content_type, _ = ContentType.objects.using(db).get_or_create(app_label='accounts_app', model='userprofile')
    permission, _ = Permission.objects.using(db).get_or_create(
        codename='can_edit_articles', content_type_id=content_type.id,
        defaults={'name': 'Can write and save article/report drafts'},
    )
    linked = set()
    existing = set()
    for account in MemberAccount.objects.using('turso_db').select_related('submission').filter(user_id__isnull=False):
        linked.add(account.user_id)
        member = account.submission
        if any(str(name).strip().lower() == 'content' for name in (member.assigned_departments or [])):
            existing.add(account.user_id)
    # Older portal accounts resolve their member by email when no explicit link exists.
    by_email = {}
    for member in Submission.objects.using('turso_db').only('candidate_email', 'assigned_departments'):
        if any(str(name).strip().lower() == 'content' for name in (member.assigned_departments or [])):
            email = (member.candidate_email or '').strip().lower()
            if email:
                by_email[email] = True
    for user in User.objects.using(db).filter(is_active=True).only('id', 'email'):
        if user.id not in linked and (user.email or '').strip().lower() in by_email:
            existing.add(user.id)
    through = User.user_permissions.through
    through.objects.using(db).bulk_create(
        [through(user_id=user_id, permission_id=permission.id) for user_id in existing],
        ignore_conflicts=True,
    )


class Migration(migrations.Migration):
    dependencies = [
        ('accounts_app', '0027_accountemailhistory_new_notice_sent_at_and_more'),
        ('career_app', '0004_structured_fields_and_new_models'),
    ]

    operations = [migrations.RunPython(grant_existing_writers, migrations.RunPython.noop)]
