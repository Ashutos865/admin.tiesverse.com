"""Atomically publish one Android release to the configured OTA path."""

import json
import os
import shutil
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Publish a signed Android APK and its OTA manifest atomically.'

    def add_arguments(self, parser):
        parser.add_argument('--apk', required=True, help='Path to the signed release APK.')
        parser.add_argument('--version-name', required=True)
        parser.add_argument('--version-code', required=True, type=int)
        parser.add_argument('--release-notes', default='')

    def handle(self, *args, **options):
        source = Path(options['apk']).resolve()
        destination_value = (getattr(settings, 'APP_APK_PATH', '') or '').strip()
        manifest_value = (getattr(settings, 'APP_APK_MANIFEST_PATH', '') or '').strip()
        if not destination_value:
            raise CommandError('APP_APK_PATH is not configured.')
        if options['version_code'] <= 0:
            raise CommandError('--version-code must be positive.')
        version_name = options['version_name'].strip()
        if not version_name:
            raise CommandError('--version-name cannot be empty.')
        if not source.is_file() or source.stat().st_size == 0:
            raise CommandError(f'APK does not exist or is empty: {source}')
        with source.open('rb') as handle:
            if handle.read(2) != b'PK':
                raise CommandError('The source is not an Android APK/ZIP file.')

        destination = Path(destination_value).resolve()
        manifest = Path(manifest_value or f'{destination}.json').resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        manifest.parent.mkdir(parents=True, exist_ok=True)

        self._replace_file(source, destination)
        payload = {
            'version_name': version_name,
            'version_code': options['version_code'],
            'minimum_supported_version_code': options['version_code'],
            'mandatory': True,
            'release_notes': options['release_notes'].strip(),
        }
        self._replace_json(payload, manifest)
        self.stdout.write(self.style.SUCCESS(
            f'Published {version_name} ({options["version_code"]}) to {destination}'
        ))

    @staticmethod
    def _replace_file(source, destination):
        fd, temporary = tempfile.mkstemp(prefix='.apk-', dir=destination.parent)
        try:
            with os.fdopen(fd, 'wb') as output, source.open('rb') as input_file:
                shutil.copyfileobj(input_file, output, length=1024 * 1024)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    @staticmethod
    def _replace_json(payload, destination):
        fd, temporary = tempfile.mkstemp(prefix='.manifest-', dir=destination.parent)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as output:
                json.dump(payload, output, ensure_ascii=False, indent=2)
                output.write('\n')
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
