from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed

from .account_status import account_access_allowed
from .portal_session import require_portal_session


class RevocableJWTAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if not account_access_allowed(user):
            raise AuthenticationFailed('This account no longer has access.', code='user_inactive')
        require_portal_session(user, validated_token)
        return user
