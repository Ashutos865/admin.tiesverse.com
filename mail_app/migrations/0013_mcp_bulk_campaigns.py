from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('mail_app', '0012_mcp_roles_and_send')]

    operations = [
        migrations.AddField(
            model_name='mailbulkjob', name='mcp_origin',
            field=models.BooleanField(default=False),
        ),
        migrations.AlterField(
            model_name='mailmcpgrant', name='role',
            field=models.CharField(choices=[
                ('reader', 'Read only'),
                ('composer', 'Read and draft'),
                ('sender', 'Read, draft and send bounded messages and campaigns'),
            ], default='reader', max_length=10),
        ),
        migrations.AlterField(
            model_name='mailauditlog', name='action',
            field=models.CharField(choices=[
                ('created_mailbox', 'Created mailbox'),
                ('updated_mailbox', 'Updated mailbox'),
                ('archived_mailbox', 'Archived mailbox'),
                ('restored_mailbox', 'Restored mailbox'),
                ('set_password', 'Set/rotated shared password'),
                ('granted_access', 'Granted access'),
                ('revoked_access', 'Revoked access'),
                ('viewed_mailbox', 'Viewed mailbox'),
                ('read_message', 'Read message'),
                ('deleted_message', 'Deleted message'),
                ('restored_message', 'Restored message'),
                ('updated_avatar', 'Updated mailbox picture'),
                ('shared_login', 'Shared-mailbox login'),
                ('sso_login', 'Signed in from the admin panel'),
                ('sent_scheduled', 'Sent a scheduled message'),
                ('bulk_started', 'Started a bulk send'),
                ('created_task', 'Turned a message into a task'),
                ('granted_admin', 'Made someone a mail administrator'),
                ('revoked_admin', 'Removed mail administration'),
                ('updated_mailbox_owner', 'Reassigned a mailbox'),
                ('mcp_read_message', 'MCP read a message'),
                ('mcp_created_draft', 'MCP created a draft'),
                ('mcp_created_bulk_draft', 'MCP created a bulk draft'),
                ('mcp_granted_access', 'Granted MCP access'),
                ('mcp_revoked_access', 'Revoked MCP access'),
                ('mcp_queued_send', 'MCP queued a message'),
                ('mcp_started_bulk', 'MCP started a bulk send'),
                ('mcp_canceled_bulk', 'MCP canceled a bulk send'),
                ('created_alias', 'Created alias'),
                ('updated_alias', 'Updated alias'),
                ('disabled_alias', 'Disabled alias'),
            ], max_length=30),
        ),
    ]
