from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from rest_framework.test import APIClient

from .models import RoadmapItem


class RoadmapApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = get_user_model().objects.create_user(username='roadmap_editor', password='test-only-password')

    def test_public_feed_contains_only_published_items(self):
        RoadmapItem.objects.create(title='Public launch', is_published=True)
        RoadmapItem.objects.create(title='Private idea', is_published=False)
        response = self.client.get('/api/public/roadmap/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item['title'] for item in response.data['items']], ['Public launch'])

    def test_admin_requires_model_permissions(self):
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get('/api/roadmap/items/').status_code, 403)
        self.user.user_permissions.add(Permission.objects.get(codename='view_roadmapitem'))
        self.user = get_user_model().objects.get(pk=self.user.pk)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get('/api/roadmap/items/').status_code, 200)
        self.assertEqual(self.client.post('/api/roadmap/items/', {'title': 'New item'}).status_code, 403)
        self.user.user_permissions.add(Permission.objects.get(codename='add_roadmapitem'))
        self.user = get_user_model().objects.get(pk=self.user.pk)
        self.client.force_authenticate(self.user)
        response = self.client.post('/api/roadmap/items/', {'title': 'New item'})
        self.assertEqual(response.status_code, 201)
        self.assertFalse(RoadmapItem.objects.get(pk=response.data['id']).is_published)

    def test_publishing_makes_item_visible(self):
        self.client.force_authenticate(self.user)
        self.user.user_permissions.add(Permission.objects.get(codename='add_roadmapitem'))
        item = self.client.post('/api/roadmap/items/', {'title': 'New product', 'kind': 'Product', 'is_published': True})
        self.assertEqual(item.status_code, 201)
        self.assertEqual(self.client.get('/api/public/roadmap/').data['items'][0]['title'], 'New product')

    def test_legacy_import_is_draft_and_idempotent(self):
        self.client.force_authenticate(self.user)
        self.user.user_permissions.add(Permission.objects.get(codename='add_roadmapitem'))
        self.user = get_user_model().objects.get(pk=self.user.pk)
        self.client.force_authenticate(self.user)
        rows = [{'id': 7, 'title': 'Old item', 'description': 'Existing detail', 'target': '2027-01-01', 'kind': 'Product', 'status': 'Planned', 'priority': 'High'}]
        first = self.client.post('/api/roadmap/import/', rows, format='json')
        second = self.client.post('/api/roadmap/import/', rows, format='json')
        self.assertEqual(first.data['imported'], 1)
        self.assertEqual(second.data['already_present'], 1)
        self.assertFalse(RoadmapItem.objects.get(legacy_id=7).is_published)
        self.assertEqual(self.client.get('/api/public/roadmap/').data['items'], [])
