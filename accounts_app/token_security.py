"""Reject refresh tokens issued before a user's password changed."""
import hmac

from django.contrib.auth import get_user_model
from rest_framework_simplejwt.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.utils import get_md5_hash_password
from rest_framework_simplejwt.views import TokenRefreshView
from .account_status import account_access_allowed
from .portal_session import require_portal_session


class RevocableTokenRefreshSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        token = RefreshToken(attrs['refresh'])
        user_id = token.get(api_settings.USER_ID_CLAIM)
        user = get_user_model().objects.filter(**{api_settings.USER_ID_FIELD: user_id}).first() if user_id else None
        expected = get_md5_hash_password(user.password) if account_access_allowed(user) else ''
        actual = token.get(api_settings.REVOKE_TOKEN_CLAIM, '')
        if not expected or not hmac.compare_digest(str(actual), expected):
            raise AuthenticationFailed('This session has expired. Please sign in again.', code='password_changed')
        require_portal_session(user, token)
        return super().validate(attrs)


class RevocableTokenRefreshView(TokenRefreshView):
    serializer_class = RevocableTokenRefreshSerializer
