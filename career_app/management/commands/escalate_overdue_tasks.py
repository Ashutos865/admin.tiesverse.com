"""Nightly: email HR and super admins a digest of overdue tasks.

A task is escalated ONCE (marked with overdue_escalated_at) when its due_date is
in the past and it isn't Done/Cancelled — so HR is told the first night a
task goes overdue, not every night after.

    manage.py escalate_overdue_tasks
"""
from django.core.management.base import BaseCommand
from django.utils import timezone

from career_app.models import Task
from career_app.notification_recipients import hr_notice_recipients
from config.email_utils import send_email, render_email


class Command(BaseCommand):
    help = 'Email HR and super admins about newly overdue tasks.'

    def handle(self, *args, **opts):
        today = timezone.now().date()
        overdue = list(
            Task.objects.filter(due_date__lt=today, overdue_escalated_at__isnull=True)
            .exclude(status__in=[Task.STATUS_DONE, Task.STATUS_CANCELLED])
            .select_related('assigned_to', 'assigned_by')
        )
        if not overdue:
            self.stdout.write('No new overdue tasks to escalate.')
            return

        rows = []
        for t in overdue:
            assignee = t.assigned_to.candidate_name if t.assigned_to_id else (t.assigned_to_department or 'Unassigned')
            lead = t.assigned_by.candidate_name if t.assigned_by_id else '—'
            days = (today - t.due_date).days
            rows.append((t.title[:80], f'{assignee} · lead {lead} · due {t.due_date} · {days}d overdue · {t.progress}%'))

        html, text = render_email(
            heading='Overdue tasks need attention',
            paragraphs=[f'{len(overdue)} task(s) have passed their deadline without being completed:'],
            info_rows=rows,
            footer_note='Automated escalation from the Tiesverse task board.',
        )

        sent = 0
        for _name, email in hr_notice_recipients():
            if send_email(email, f'[HR] {len(overdue)} overdue task(s)', html, text_body=text, career_related=True):
                sent += 1

        if not sent:
            self.stdout.write(self.style.WARNING('No eligible HR/super admin was notified; overdue tasks remain pending.'))
            return

        # Mark escalated so we don't nag every night.
        now = timezone.now()
        for t in overdue:
            t.overdue_escalated_at = now
            t.save(update_fields=['overdue_escalated_at'])

        self.stdout.write(self.style.SUCCESS(
            f'Escalated {len(overdue)} overdue task(s); notified {sent} HR/super admin(s).'
        ))
