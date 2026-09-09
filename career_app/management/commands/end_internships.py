"""End internship terms that have passed, and issue the certificate.

    manage.py end_internships --dry-run    # show who would be affected
    manage.py end_internships              # do it (needs INTERNSHIP_AUTO_END on)

Runs daily. Nobody is ever ended without the evening-before warning having
been delivered first; see career_app/internship_end.py for the guardrails.
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'End internships whose term has passed, issuing the completion certificate.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='Report who would be affected and change nothing.')

    def handle(self, *args, **opts):
        from career_app import internship_end
        dry = bool(opts.get('dry_run'))
        if dry:
            self.stdout.write('DRY RUN: nothing is ended, issued or emailed')
        counts = internship_end.run(dry_run=dry, say=self.stdout.write)
        self.stdout.write(('DRY RUN ' if dry else '') + str(counts))
