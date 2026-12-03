from rest_framework import serializers
from .models import RoadmapItem, RoadmapSettings


class RoadmapItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = RoadmapItem
        fields = ('id', 'title', 'description', 'kind', 'status', 'priority',
                  'target_date', 'image_url', 'link_url', 'is_published',
                  'created_at', 'updated_at')
        read_only_fields = ('id', 'created_at', 'updated_at')

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('Enter a title.')
        return value


class RoadmapSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = RoadmapSettings
        fields = ('cover_url', 'updated_at')
        read_only_fields = ('updated_at',)
