"""Superuser account and route controls; OAuth callbacks never expose credentials."""

import json
import os
import secrets
from urllib.parse import urlparse

import requests
from rest_framework import serializers
from django.db import transaction
from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.urls import reverse
from django.utils import timezone
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import SocialAccount, SocialOAuthApp, SocialPublication, SocialRoute
from .social_connections import (
    app_credentials, complete_instagram, complete_youtube, consume_attempt,
    seal, start_authorization, unseal,
)
from .social_errors import SocialConfigError
from .social_views import IsSocialAdmin
from .social_schedule import reserve_slot
from .social_validation import validation_response


def _account_row(account):
    return {'id': account.pk, 'provider': account.provider,
            'provider_id': account.provider_id, 'display_name': account.display_name,
            'connected': account.connected, 'expires_at': account.expires_at,
            'last_synced_at': account.last_synced_at, 'source_mode': account.source_mode,
            'username': account.username, 'connection_error': account.connection_error,
            'comment_access': 'https://www.googleapis.com/auth/youtube.force-ssl' in account.oauth_scopes}


def _route_row(route):
    return {'id': route.pk, 'source_id': route.source_id,
            'source_name': route.source.display_name,
            'destination_id': route.destination_id,
            'destination_name': route.destination.display_name,
            'enabled': route.enabled, 'enabled_at': route.enabled_at,
            'publication_count': route.publications.count(),
            'comment_access': 'https://www.googleapis.com/auth/youtube.force-ssl' in route.destination.oauth_scopes,
            **{field: getattr(route, field) for field in (
                'starts_at', 'ends_at', 'interval_minutes', 'next_slot_at', 'last_uploaded_at',
                'rewrite_metadata', 'editorial_context', 'auto_approve', 'rights_confirmed',
                'keep_original_audio', 'youtube_privacy', 'made_for_kids', 'post_first_comment')}}


class RouteSettingsSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(required=False)
    starts_at = serializers.DateTimeField(required=False, allow_null=True)
    ends_at = serializers.DateTimeField(required=False, allow_null=True)
    interval_minutes = serializers.IntegerField(min_value=0, max_value=525600, required=False)
    rewrite_metadata = serializers.BooleanField(required=False)
    editorial_context = serializers.CharField(max_length=2000, allow_blank=True, required=False)
    auto_approve = serializers.BooleanField(required=False)
    rights_confirmed = serializers.BooleanField(required=False)
    keep_original_audio = serializers.BooleanField(required=False)
    youtube_privacy = serializers.ChoiceField(choices=['private', 'unlisted', 'public'], required=False)
    made_for_kids = serializers.BooleanField(required=False)
    post_first_comment = serializers.BooleanField(required=False)
    reschedule_pending = serializers.BooleanField(required=False)


def _callback_url(request, provider):
    url = request.build_absolute_uri(reverse('social-oauth-callback', args=[provider]))
    parsed = urlparse(url)
    if parsed.scheme != 'https' and parsed.hostname not in ('localhost', '127.0.0.1'):
        raise SocialConfigError('OAuth callbacks require HTTPS outside local development.')
    return url


class SocialConnectionsView(APIView):
    permission_classes = [IsSocialAdmin]

    def get(self, request):
        apps = {app.provider for app in SocialOAuthApp.objects.all()}
        routes = SocialRoute.objects.select_related('source', 'destination').all().order_by('id')
        try:
            callbacks = {provider: _callback_url(request, provider)
                         for provider in ('instagram', 'youtube')}
        except SocialConfigError as exc:
            return Response({'error': str(exc)}, status=400)
        return Response({
            'encryption_ready': bool(os.environ.get('SOCIAL_TOKEN_ENCRYPTION_KEY', '').strip()),
            'apps': {provider: {'configured': provider in apps,
                                'callback_url': callbacks[provider]}
                     for provider in ('instagram', 'youtube')},
            'accounts': [_account_row(account) for account in SocialAccount.objects.all().order_by('provider', 'display_name')],
            'routes': [_route_row(route) for route in routes],
        })


class SocialOAuthAppView(APIView):
    permission_classes = [IsSocialAdmin]

    def post(self, request, provider):
        if provider not in ('instagram', 'youtube'):
            return Response({'error': 'Unknown provider.'}, status=404)
        client_id = str(request.data.get('client_id') or '').strip()
        secret = str(request.data.get('client_secret') or '').strip()
        if not client_id or len(client_id) > 300 or not secret or len(secret) > 1000:
            return Response({'error': 'Enter the OAuth client ID and secret.'}, status=400)
        try:
            encrypted = seal(secret)
        except SocialConfigError as exc:
            return Response({'error': str(exc)}, status=400)
        existing = SocialOAuthApp.objects.filter(provider=provider).exists()
        SocialOAuthApp.objects.update_or_create(provider=provider, defaults={
            'client_id': client_id, 'client_secret_encrypted': encrypted})
        if existing:
            for account in SocialAccount.objects.filter(provider=provider, connected=True, source_mode='oauth'):
                _disconnect_account(account)
        return Response({'configured': True, 'reconnect_required': existing})


class SocialOAuthStartView(APIView):
    permission_classes = [IsSocialAdmin]

    def post(self, request, provider):
        if provider not in ('instagram', 'youtube'):
            return Response({'error': 'Unknown provider.'}, status=404)
        try:
            url = start_authorization(provider, request.user.pk,
                                      _callback_url(request, provider), comments=request.data.get('comments') is True)
        except SocialConfigError as exc:
            return Response({'error': str(exc)}, status=400)
        return Response({'authorization_url': url})


class SocialOAuthCallbackView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, provider):
        ok = False
        message = 'Connection failed. Check provider access and try again.'
        try:
            if provider not in ('instagram', 'youtube'):
                raise SocialConfigError('Unknown provider.')
            attempt = consume_attempt(provider, request.query_params.get('state', ''))
            if not get_user_model().objects.filter(
                    pk=attempt.admin_user_id, is_active=True, is_superuser=True).exists():
                raise SocialConfigError('The admin session is no longer active.')
            if request.query_params.get('error'):
                raise SocialConfigError('Authorization was cancelled or denied.')
            code = request.query_params.get('code', '')
            if not code or len(code) > 2000:
                raise SocialConfigError('The provider did not return an authorization code.')
            complete = complete_instagram if provider == 'instagram' else complete_youtube
            account = complete(code, attempt.redirect_uri)
            message = f'{account.display_name} connected.'
            ok = True
        except (SocialConfigError, requests.RequestException, ValueError):
            pass
        portal = urlparse(settings.ADMIN_PORTAL_URL)
        origin = f'{portal.scheme}://{portal.netloc}'
        payload = json.dumps({'type': 'tiesverse-social-oauth', 'ok': ok,
                              'message': message}).replace('<', '\\u003c')
        nonce = secrets.token_urlsafe(16)
        response = HttpResponse(
            '<!doctype html><html lang="en"><meta charset="utf-8"><title>Social connection</title>'
            f'<body><p>Connection complete. You can close this window.</p><script nonce="{nonce}">'
            f'window.opener?.postMessage({payload}, {json.dumps(origin)});window.close();'
            '</script></body></html>', content_type='text/html')
        response['Cache-Control'] = 'no-store'
        response['Referrer-Policy'] = 'no-referrer'
        response['Content-Security-Policy'] = f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'none'"
        return response


def _pause_route(route):
    route.enabled = False
    route.save(update_fields=['enabled'])
    SocialPublication.objects.filter(
        route=route, upload_started=False, status__in=('review', 'approved', 'failed'))\
        .update(status='skipped', error='Route paused before upload.')


def _disconnect_account(account):
    routes = SocialRoute.objects.filter(source=account) | SocialRoute.objects.filter(destination=account)
    for route in routes.distinct():
        _pause_route(route)
    account.connected = False
    account.access_token_encrypted = ''
    account.refresh_token_encrypted = ''
    account.expires_at = None
    account.save(update_fields=['connected', 'access_token_encrypted',
                                'refresh_token_encrypted', 'expires_at', 'updated_at'])


class SocialRouteListView(APIView):
    permission_classes = [IsSocialAdmin]

    def post(self, request):
        try:
            source_id = int(request.data.get('source_id'))
            destination_id = int(request.data.get('destination_id'))
        except (TypeError, ValueError):
            return Response({'error': 'Select both accounts.'}, status=400)
        source = SocialAccount.objects.filter(pk=source_id, provider='instagram').first()
        destination = SocialAccount.objects.filter(pk=destination_id, provider='youtube').first()
        if not source or not destination or not source.connected or not destination.connected:
            return Response({'error': 'Select a connected Instagram source and YouTube destination.'}, status=400)
        route, created = SocialRoute.objects.get_or_create(
            source=source, destination=destination)
        return Response(_route_row(route), status=201 if created else 200)


class SocialRouteDetailView(APIView):
    permission_classes = [IsSocialAdmin]

    @transaction.atomic(using='turso_db')
    def patch(self, request, pk):
        route = SocialRoute.objects.select_related('source', 'destination').filter(pk=pk).first()
        if not route:
            return Response({'error': 'Route not found.'}, status=404)
        serializer = RouteSettingsSerializer(data=request.data)
        if (error := validation_response(serializer)) is not None:
            return error
        values = dict(serializer.validated_data)
        reschedule = values.pop('reschedule_pending', False)
        enabled = values.pop('enabled', route.enabled)
        starts_at = values.get('starts_at', route.starts_at)
        ends_at = values.get('ends_at', route.ends_at)
        if ends_at and ends_at <= (starts_at or timezone.now()):
            return Response({'error': 'End time must be after the start time.'}, status=400)
        auto = values.get('auto_approve', route.auto_approve)
        rights = values.get('rights_confirmed', route.rights_confirmed)
        if auto and not rights:
            return Response({'error': 'Confirm publishing rights before enabling automatic approval.'}, status=400)
        if values.get('keep_original_audio', route.keep_original_audio) and not rights:
            return Response({'error': 'Confirm media and cross-platform audio rights before keeping audio.'}, status=400)
        if values.get('youtube_privacy', route.youtube_privacy) == 'public':
            from .social_sync import social_settings
            if not social_settings()['public_allowed']:
                return Response({'error': 'Public uploads require the YouTube API audit.'}, status=403)
        if values.get('post_first_comment', route.post_first_comment):
            if 'https://www.googleapis.com/auth/youtube.force-ssl' not in route.destination.oauth_scopes:
                return Response({'error': 'Reconnect the YouTube channel with comment access first.'}, status=409)
        if enabled and not route.enabled:
            if not route.source.connected or not route.destination.connected:
                return Response({'error': 'Reconnect both accounts first.'}, status=409)
            if route.source.provider != 'instagram' or route.destination.provider != 'youtube':
                return Response({'error': 'A route must link Instagram to YouTube.'}, status=409)
            try:
                app_credentials('youtube')
                unseal(route.destination.refresh_token_encrypted)
                if route.source.source_mode == 'oauth':
                    unseal(route.source.access_token_encrypted)
            except SocialConfigError as exc:
                return Response({'error': str(exc)}, status=409)
            if route.source.source_mode == 'oauth' and (not route.source.expires_at or route.source.expires_at <= timezone.now()):
                return Response({'error': 'Instagram authorization expired. Reconnect it.'}, status=409)
        with transaction.atomic(using='turso_db'):
            if route.publications.filter(status='processing').exists():
                return Response({'error': 'A post is processing. Wait for it to finish before changing this route.'}, status=409)
            if enabled and not route.enabled:
                route.enabled = True
                route.enabled_at = timezone.now()
            elif not enabled and route.enabled:
                _pause_route(route)
            for name, value in values.items():
                setattr(route, name, value)
            if reschedule:
                route.next_slot_at = None
            route.save()
            if reschedule:
                pending = list(route.publications.filter(
                    upload_started=False, status__in=('review', 'approved', 'failed')).order_by('created_at', 'pk'))
                for item in pending:
                    item.scheduled_for = None
                    item.save(update_fields=['scheduled_for', 'updated_at'])
                    reserve_slot(item)
        return Response(_route_row(route))

    def delete(self, request, pk):
        route = SocialRoute.objects.filter(pk=pk).first()
        if not route:
            return Response({'error': 'Route not found.'}, status=404)
        if route.publications.exists():
            return Response({'error': 'This route has publication history. Pause it instead.'}, status=409)
        route.delete()
        return Response(status=204)


class SocialAccountDisconnectView(APIView):
    permission_classes = [IsSocialAdmin]

    def post(self, request, pk):
        account = SocialAccount.objects.filter(pk=pk).first()
        if not account:
            return Response({'error': 'Account not found.'}, status=404)
        _disconnect_account(account)
        return Response(_account_row(account))
