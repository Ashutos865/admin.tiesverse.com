"""Validated operator settings; provider keys stay encrypted on the server."""

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import SocialAccount, SocialAutomationConfig
from .social_connections import seal
from .social_errors import SocialConfigError
from .social_prompts import DEFAULT_METADATA_PROMPT
from .social_public_source import parse_username
from .social_views import IsSocialAdmin
from .social_validation import validation_response


class AutomationSettingsSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(required=False)
    sync_interval_minutes = serializers.IntegerField(min_value=5, max_value=60, required=False)
    monthly_upload_limit = serializers.IntegerField(min_value=0, max_value=1000, required=False)
    ai_daily_limit = serializers.IntegerField(min_value=1, max_value=100, required=False)
    ai_model = serializers.CharField(max_length=200, required=False)
    ai_key = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    clear_ai_key = serializers.BooleanField(required=False)
    system_prompt = serializers.CharField(max_length=12000, required=False, allow_blank=True)

    def validate_ai_model(self, value):
        if value != 'openrouter/free' and not value.endswith(':free'):
            raise serializers.ValidationError('Choose openrouter/free or a model ending in :free.')
        return value


def config_row(config):
    return {'enabled': config.enabled, 'sync_interval_minutes': config.sync_interval_minutes,
            'monthly_upload_limit': config.monthly_upload_limit,
            'ai_model': config.ai_model, 'ai_configured': bool(config.ai_key_encrypted),
            'system_prompt': config.system_prompt or DEFAULT_METADATA_PROMPT,
            'ai_daily_limit': config.ai_daily_limit, 'ai_usage_date': config.ai_usage_date,
            'ai_usage_count': config.ai_usage_count, 'last_discovery_at': config.last_discovery_at,
            'sync_requested_at': config.sync_requested_at}


class SocialAutomationSettingsView(APIView):
    permission_classes = [IsSocialAdmin]

    def get(self, request):
        config, _ = SocialAutomationConfig.objects.get_or_create(pk=1)
        return Response(config_row(config))

    def patch(self, request):
        serializer = AutomationSettingsSerializer(data=request.data)
        if (error := validation_response(serializer)) is not None:
            return error
        values = dict(serializer.validated_data)
        config, _ = SocialAutomationConfig.objects.get_or_create(pk=1)
        key = values.pop('ai_key', '')
        clear = values.pop('clear_ai_key', False)
        try:
            if key:
                config.ai_key_encrypted = seal(key)
            elif clear:
                config.ai_key_encrypted = ''
        except SocialConfigError as exc:
            return Response({'error': str(exc)}, status=400)
        for name, value in values.items():
            setattr(config, name, value)
        changed = [*values, 'updated_at']
        if key or clear:
            changed.append('ai_key_encrypted')
        config.save(update_fields=changed)
        return Response(config_row(config))


class SocialPublicAccountView(APIView):
    permission_classes = [IsSocialAdmin]

    def post(self, request):
        try:
            username = parse_username(request.data.get('profile'))
        except ValueError as exc:
            return Response({'error': str(exc)}, status=400)
        existing = SocialAccount.objects.filter(provider='instagram', source_mode='oauth',
                                                  display_name__iexact=username).first()
        if existing:
            return Response({'error': 'This profile already has an official connection. Use that source.'}, status=409)
        account = SocialAccount.objects.filter(provider='instagram', source_mode='public', username=username).first()
        if account:
            account.connected = True
            account.connection_error = ''
            account.save(update_fields=['connected', 'connection_error', 'updated_at'])
        else:
            account = SocialAccount.objects.create(provider='instagram', provider_id=f'public:{username}',
                                                    display_name=username, username=username, source_mode='public')
        return Response({'id': account.pk, 'display_name': account.display_name, 'source_mode': 'public'}, status=201)
