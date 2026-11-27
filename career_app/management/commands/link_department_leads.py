"""One-time backfill: resolve every department's lead links from the names.

    manage.py link_department_leads --dry-run   # show what would link
    manage.py link_department_leads             # do it

Safe to re-run; the save-signal keeps links fresh afterwards.
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Resolve HRDepartment lead/co_lead links from the typed names.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **opts):
        from career_app.dept_links import _match, resolve_links
        from career_app.models import HRDepartment

        dry = opts['dry_run']
        linked = ambiguous = 0
        for dep in HRDepartment.objects.all():
            lead, co = _match(dep.lead_name), _match(dep.co_lead_name)
            self.stdout.write(
                f'{dep.name:24s} lead={dep.lead_name!r:30s} -> '
                f'{lead.candidate_name if lead else "(no unique match)"}'
                + (f' | co={dep.co_lead_name!r} -> '
                   f'{co.candidate_name if co else "(no unique match)"}'
                   if dep.co_lead_name else ''))
            if (dep.lead_name and not lead) or (dep.co_lead_name and not co):
                ambiguous += 1
            if not dry and resolve_links(dep):
                linked += 1
        self.stdout.write(self.style.SUCCESS(
            f'{"would update" if dry else "updated"}: {linked} dept(s); '
            f'name(s) without a unique member match: {ambiguous} '
            f'(those keep the old name-string behaviour)'))
