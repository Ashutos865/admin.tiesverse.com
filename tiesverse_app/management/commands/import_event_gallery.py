import re
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand, CommandError

from tiesverse_app.gallery_service import create_gallery_photo, delete_gallery_assets
from tiesverse_app.models import EventGalleryPhoto


def natural_key(path):
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r'(\d+)', path.name)]


class Command(BaseCommand):
    help = 'Import and compress a directory of event photographs.'

    def add_arguments(self, parser):
        parser.add_argument('source')
        parser.add_argument('--event', default='brics-2026')
        parser.add_argument('--storage', choices=('local', 'cloudinary'))
        parser.add_argument('--replace', action='store_true')
        parser.add_argument('--limit', type=int)

    def handle(self, *args, **options):
        source = Path(options['source']).expanduser().resolve()
        if not source.is_dir():
            raise CommandError(f'Source directory does not exist: {source}')

        files = [
            path for path in source.rglob('*')
            if path.is_file()
            and '__MACOSX' not in path.parts
            and not path.name.startswith('._')
            and path.suffix.lower() in {'.jpg', '.jpeg', '.png', '.webp'}
        ]
        files.sort(key=natural_key)
        if options['limit']:
            files = files[:max(0, options['limit'])]
        if not files:
            raise CommandError('No supported image files were found.')

        event_slug = options['event']
        existing = EventGalleryPhoto.objects.filter(event_slug=event_slug)
        if existing.exists() and not options['replace']:
            raise CommandError(
                f'{event_slug} already has photographs. Use --replace to rebuild it.')
        if options['replace']:
            for photo in existing:
                delete_gallery_assets(photo)
                photo.delete()

        original_total = stored_total = 0
        for index, path in enumerate(files):
            with path.open('rb') as stream:
                upload = File(stream, name=path.name)
                photo = create_gallery_photo(
                    upload,
                    event_slug,
                    sort_order=index,
                    storage_backend=options['storage'],
                )
            original_total += photo.original_bytes
            stored_total += photo.image_bytes + photo.thumbnail_bytes
            if index == 0 or (index + 1) % 10 == 0 or index + 1 == len(files):
                self.stdout.write(f'Compressed {index + 1}/{len(files)}')

        saved = round((1 - stored_total / original_total) * 100) if original_total else 0
        self.stdout.write(self.style.SUCCESS(
            f'Imported {len(files)} photos for {event_slug}; '
            f'{original_total:,} bytes became {stored_total:,} bytes ({saved}% smaller).'))
