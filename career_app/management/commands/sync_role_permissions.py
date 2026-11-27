"""Grant every role-group its default permissions.

Run at deploy (and any time you change role_permissions.py):

    python manage.py sync_role_permissions

Additive and idempotent — safe to run repeatedly; never removes manually-granted
per-person or per-group permissions.
"""
from django.core.management.base import BaseCommand

from career_app.role_permissions import sync_group_permissions


class Command(BaseCommand):
    help = "Grant each role-group (Members, Team Leads, HR, …) its default permissions."

    def add_arguments(self, parser):
        parser.add_argument('--report-drift', action='store_true',
                            help='Also list permissions each role group holds BEYOND '
                                 'its defaults (the sync is additive and never strips; '
                                 'this makes the drift visible — audit gap R5).')

    def handle(self, *args, **options):
        if options.get('report_drift'):
            self._report_drift()
        # career_app is routed to turso_db, so its model permissions are created
        # on turso_db by post_migrate — NOT on the 'default' DB where auth lives.
        # Ensure they exist in 'default' first so brand-new models (e.g. Project)
        # are grantable. Idempotent.
        from django.apps import apps
        from django.contrib.auth.management import create_permissions
        for label in ('career_app', 'tiesverse_app', 'webinar_app'):
            try:
                create_permissions(apps.get_app_config(label), verbosity=0, using='default')
            except Exception as exc:  # noqa: BLE001
                self.stdout.write(f"  (permission ensure for {label}: {exc})")

        summary = sync_group_permissions(report=self.stdout.write)
        for group, n in summary.items():
            self.stdout.write(f"  {group}: {n} permission(s)")

        # HR is also a department (so HR staff show up under the department
        # structure with everyone else). Idempotent.
        from career_app.models import HRDepartment
        _, created = HRDepartment.objects.get_or_create(
            name='HR', defaults={'description': 'Human Resources', 'is_active': True})
        self.stdout.write(f"  HR department: {'created' if created else 'exists'}")

        self.stdout.write(self.style.SUCCESS("Role permissions synced."))

    def _report_drift(self):
        from django.contrib.auth.models import Group
        from career_app.role_permissions import GROUP_PERMISSIONS
        self.stdout.write('--- drift report (extras beyond role defaults; NOT removed) ---')
        for group_name, defaults in GROUP_PERMISSIONS.items():
            g = Group.objects.filter(name=group_name).first()
            if not g:
                continue
            have = {p.codename for p in g.permissions.all()}
            extra = sorted(have - set(defaults))
            if extra:
                self.stdout.write(f'{group_name}: +{len(extra)} extra: {", ".join(extra[:10])}'
                                  + (' …' if len(extra) > 10 else ''))
        self.stdout.write('--- end drift report ---')
