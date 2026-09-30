import importlib
from types import SimpleNamespace

from django.apps import apps
from django.test import TestCase
from rest_framework.exceptions import ValidationError

from .models import ContentItem, STATUS_CHOICES
from .serializers import ContentItemSerializer
from .services import CONTENT_TO_TASK, TASK_TO_CONTENT


class ContentStageTests(TestCase):
    databases = {'default', 'turso_db'}

    def test_exact_six_stages_and_task_mapping(self):
        self.assertEqual(STATUS_CHOICES, [
            ('writing', 'Writing'), ('editing', 'Editing'),
            ('designing', 'Designing'), ('published', 'Published'),
            ('rejected', 'Rejected'), ('reassigned', 'Reassigned'),
        ])
        self.assertEqual(CONTENT_TO_TASK, {
            'writing': 'todo', 'editing': 'in_progress',
            'designing': 'in_progress', 'published': 'done',
            'rejected': 'todo', 'reassigned': 'todo',
        })
        self.assertEqual(TASK_TO_CONTENT, {'done': 'published', 'review': 'editing'})
        field = ContentItemSerializer().fields['status']
        for value, _ in STATUS_CHOICES:
            self.assertEqual(field.run_validation(value), value)
        for old in ('idea', 'scripting', 'design', 'review', 'scheduled'):
            with self.assertRaises(ValidationError):
                field.run_validation(old)

    def test_legacy_rows_migrate_without_publishing_them(self):
        old_stages = ['idea', 'scripting', 'design', 'editing', 'review', 'scheduled', 'published']
        for stage in old_stages:
            ContentItem.objects.create(title=f'Old {stage}', status=stage)

        migration = importlib.import_module('content_app.migrations.0016_simplify_content_stages')
        editor = SimpleNamespace(connection=SimpleNamespace(alias='turso_db'))
        migration.migrate_stages(apps, editor)

        actual = dict(ContentItem.objects.values_list('title', 'status'))
        self.assertEqual(actual, {
            'Old idea': 'writing', 'Old scripting': 'writing',
            'Old design': 'designing', 'Old editing': 'editing',
            'Old review': 'editing', 'Old scheduled': 'editing',
            'Old published': 'published',
        })
