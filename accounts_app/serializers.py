from django.contrib.auth.models import User, Permission
from django.contrib.contenttypes.models import ContentType
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from .models import Setting, UserProfile, EmailTemplate, EmailCampaign, FeaturedContent, EmailDraft, EmailSendLog, SiteNavCategory


class PermissionSerializer(serializers.ModelSerializer):
    """Serializes Django's built-in Permission model."""
    app_label = serializers.CharField(source='content_type.app_label', read_only=True)
    model = serializers.CharField(source='content_type.model', read_only=True)

    class Meta:
        model = Permission
        fields = ('id', 'codename', 'name', 'app_label', 'model')


class UserProfileSerializer(serializers.ModelSerializer):
    def validate_session_timeout(self, value):
        if not 5 <= value <= 1440:
            raise serializers.ValidationError('Choose 5 to 1440 minutes.')
        return value

    class Meta:
        model = UserProfile
        fields = (
            'display_name', 'bio', 'email_notifications', 'push_notifications',
            'weekly_reports', 'two_factor_enabled', 'session_timeout', 'theme', 'accent_color',
            'avatar_url',
        )


class EmailTemplateSerializer(serializers.ModelSerializer):
    # Generated server-side (or provided only in HTML mode), so never required.
    body_html = serializers.CharField(required=False, allow_blank=True)
    content_json = serializers.JSONField(required=False)

    class Meta:
        model = EmailTemplate
        fields = (
            'id', 'key', 'name', 'description', 'subject', 'from_name', 'from_email',
            'content_json', 'body_html', 'is_enabled', 'allow_attachment', 'variables',
            'is_custom', 'html_mode', 'updated_at', 'updated_by',
        )
        # body_html is derived unless html_mode; key/is_custom are managed by the view.
        read_only_fields = ('id', 'key', 'is_custom', 'updated_at', 'updated_by')


class EmailCampaignSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmailCampaign
        fields = '__all__'
        read_only_fields = ('id', 'created_at')


class FeaturedContentSerializer(serializers.ModelSerializer):
    class Meta:
        model = FeaturedContent
        fields = '__all__'
        read_only_fields = ('id', 'created_at', 'updated_at')


class SiteNavCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = SiteNavCategory
        fields = '__all__'
        read_only_fields = ('id', 'created_at', 'updated_at')


class UserSerializer(serializers.ModelSerializer):
    """
    Handles user CRUD with an optional 'permissions' field.
    When creating/updating a user, you can pass a list of permission codenames
    (e.g. ['add_event', 'view_article']) to assign permissions.
    """
    profile = UserProfileSerializer(required=False)
    permissions = serializers.ListField(
        child=serializers.CharField(),
        write_only=True,
        required=False,
        default=[]
    )
    user_permissions = serializers.SerializerMethodField(read_only=True)
    group_permissions = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = User
        fields = (
            'id', 'username', 'email', 'is_staff', 'is_superuser',
            'is_active', 'password', 'permissions', 'user_permissions',
            'group_permissions', 'profile'
        )
        extra_kwargs = {'password': {'write_only': True}}

    def get_user_permissions(self, obj):
        """Direct permissions assigned to this user (editable in the matrix)."""
        return list(obj.user_permissions.values_list('codename', flat=True))

    def get_group_permissions(self, obj):
        """Permissions the user INHERITS from their role/group (e.g. a Team Lead's
        default HR-view access). These are granted via the Django Group, so they
        won't appear in `user_permissions` — the Permissions matrix shows them as
        granted (from role), read-only, so 'default access' is visible/marked."""
        return list(
            Permission.objects.filter(group__user=obj)
            .values_list('codename', flat=True).distinct()
        )

    def validate_is_active(self, value):
        if value and self.instance:
            from .account_status import member_record_allows_access
            if not member_record_allows_access(self.instance):
                raise serializers.ValidationError(
                    'HR has disabled this membership. Restore the member in HR before enabling login.')
        return value

    def validate_permissions(self, value):
        if self.instance:
            from .account_status import account_access_allowed
            if not account_access_allowed(self.instance):
                raise serializers.ValidationError(
                    'Permissions cannot be changed while this account is disabled or offboarded.')
        return value

    def create(self, validated_data):
        permission_codenames = validated_data.pop('permissions', [])
        password = validated_data.pop('password', None)
        profile_data = validated_data.pop('profile', None)
        user = super().create(validated_data)
        if password:
            user.set_password(password)
            user.save()
        if permission_codenames:
            self._assign_permissions(user, permission_codenames)
        
        # Profile is created by signal, update any provided fields
        if profile_data:
            profile, _ = UserProfile.objects.get_or_create(user=user)
            for attr, val in profile_data.items():
                setattr(profile, attr, val)
            profile.save()
        return user

    def update(self, instance, validated_data):
        permission_codenames = validated_data.pop('permissions', None)
        password = validated_data.pop('password', None)
        profile_data = validated_data.pop('profile', None)
        user = super().update(instance, validated_data)
        if password:
            user.set_password(password)
            user.save()
        if permission_codenames is not None:
            self._assign_permissions(user, permission_codenames)
        
        # Get or create profile and update fields
        if profile_data is not None:
            profile, _ = UserProfile.objects.get_or_create(user=user)
            for attr, val in profile_data.items():
                setattr(profile, attr, val)
            profile.save()
        return user

    def _assign_permissions(self, user, codenames):
        """Clear existing permissions and assign the new set."""
        # Filter to only our app-level permissions
        app_labels = ['tiesverse_app', 'career_app', 'webinar_app', 'accounts_app', 'hr_app']
        perms = Permission.objects.filter(
            codename__in=codenames,
            content_type__app_label__in=app_labels
        )
        user.user_permissions.set(perms)


class SelfProfileUpdateSerializer(serializers.Serializer):
    profile = UserProfileSerializer(required=False)
    email = serializers.EmailField(required=False, allow_blank=True)

    def validate(self, attrs):
        extra = set(self.initial_data) - {'profile', 'email'}
        if extra:
            raise serializers.ValidationError('Account identity and permissions must be changed in User Management.')
        if 'email' in attrs and attrs['email'] != self.instance.email:
            raise serializers.ValidationError({'email': 'Ask an admin to change the account email in User Management.'})
        return attrs

    def update(self, instance, validated_data):
        profile_data = validated_data.get('profile', {})
        profile, _ = UserProfile.objects.get_or_create(user=instance)
        for key, value in profile_data.items():
            setattr(profile, key, value)
        profile.save()
        return instance


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    """
    Extends the default JWT serializer to embed user role and
    permission information directly into the access token payload.
    """
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)

        # Basic identity claims
        token['username'] = user.username
        token['is_superuser'] = user.is_superuser
        token['is_staff'] = user.is_staff

        # Embed all permissions (direct + group) as codenames so the frontend
        # can check can_delegate_permissions regardless of how it was granted.
        if user.is_superuser:
            token['permissions'] = ['__all__']
        else:
            direct = set(user.user_permissions.values_list('codename', flat=True))
            group = set(
                Permission.objects.filter(group__user=user).values_list('codename', flat=True)
            )
            codenames = direct | group

            # ── Webinar portal capabilities → permission codenames ────────────────
            #
            # The Webinar "Portal Access" screen grants capabilities
            # (edit_event, manage_registrations…) stored in WebinarAccess.
            # The sidebar and route guards, however, gate on Django model
            # permission codenames, which those grants never touch — so a
            # member could be given six capabilities and still see no
            # Webinar Portal at all, which is exactly what happened.
            #
            # Rather than teach the frontend a second authorisation system,
            # the capabilities are translated into the codenames it already
            # understands. These are added to the TOKEN only: no Django
            # permission is actually assigned, so this cannot widen access
            # anywhere the capability system does not already allow, and the
            # API endpoints keep enforcing the real capability checks.
            try:
                from webinar_app.webinar_access import member_capabilities
                caps = member_capabilities(user)
                if caps:
                    # 'view' alone must reveal the portal and its read-only
                    # screens; the write capabilities add the codenames the
                    # matching menu entries look for.
                    cap_perms = {
                        'view': [
                            'view_webinarevent', 'view_registrationform',
                            'view_calendarevent', 'view_eventregistration',
                            'view_eventspeaker', 'view_event',
                        ],
                        'edit_event': [
                            'add_webinarevent', 'change_webinarevent',
                            'add_event', 'change_event', 'delete_event',
                        ],
                        'manage_registrations': ['add_eventregistration'],
                        'manage_speakers': ['add_eventspeaker'],
                    }
                    for cap in caps:
                        codenames.update(cap_perms.get(cap, []))
            except Exception:  # noqa: BLE001
                # Never let this break sign-in: a member who cannot be
                # resolved simply keeps the permissions they already had.
                logging.getLogger(__name__).exception(
                    'webinar capability → permission mapping failed for %s', user,
                )
            # The Career Portal has the same two systems; same bridge.
            try:
                from career_app.career_access import member_capabilities as _career_caps, TOKEN_PERMS as _career_perms
                for cap in _career_caps(user):
                    codenames.update(_career_perms.get(cap, []))
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception(
                    'career capability → permission mapping failed for %s', user,
                )

            # The HR Portal, same bridge again. Without this block the HR
            # Portal was the one portal with no capability system: access came
            # only from portal_role, so an HR *department* member saw nothing.
            try:
                from career_app.hr_access import member_capabilities as _hr_caps, TOKEN_PERMS as _hr_perms
                for cap in _hr_caps(user):
                    codenames.update(_hr_perms.get(cap, []))
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception(
                    'HR capability → permission mapping failed for %s', user,
                )

            # The Content Calendar, same bridge again. Its codenames are
            # pseudo names (content_edit_all, …) so a calendar grant can never
            # reveal the Articles portal, which gates on the real
            # accounts_app.can_publish_articles.
            try:
                from content_app.content_access import (
                    member_capabilities as _content_caps, TOKEN_PERMS as _content_perms,
                )
                for cap in _content_caps(user):
                    codenames.update(_content_perms.get(cap, []))
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception(
                    'Content capability → permission mapping failed for %s', user,
                )

            token['permissions'] = list(codenames)

        return token

    def validate(self, attrs):
        # Crew ID Standard: allow signing in with a Crew ID (CRW-A-0247) OR a work
        # email/username. If the submitted identifier looks like a Crew ID, silently
        # resolve it to the member's real username BEFORE authentication. On any
        # failure we fall through unchanged so the generic "no active account" error
        # is identical — never revealing whether a given Crew ID exists.
        uf = self.username_field  # usually 'username'
        submitted = (attrs.get(uf) or '').strip()
        try:
            from career_app.crew_id import CREW_ID_RE
            if submitted and CREW_ID_RE.match(submitted.upper()):
                from career_app.models import OnboardingSubmission, MemberAccount
                from django.contrib.auth import get_user_model
                sub = (OnboardingSubmission.objects
                       .filter(crew_id__iexact=submitted).only('id').first())
                if sub:
                    acct = MemberAccount.objects.filter(submission=sub).only('user').first()
                    if acct and acct.user_id:
                        # MemberAccount lives on turso_db but auth.User on the default
                        # DB — resolve the user with a SEPARATE query (NOT the cross-DB
                        # relation / select_related, which raises "no such table").
                        User = get_user_model()
                        u = User.objects.filter(pk=acct.user_id).only('username').first()
                        if u:
                            attrs[uf] = u.username   # swap in the real username
        except Exception:  # noqa: BLE001 — never let resolution break login; fall through
            pass

        # Authenticates + runs the stock is_active check, then enforces offboarding:
        # if this member's last working day has arrived, revoke access and block login.
        data = super().validate(attrs)
        from rest_framework_simplejwt.exceptions import AuthenticationFailed
        try:
            from career_app.offboarding import enforce_offboarding_on_login
            revoked = enforce_offboarding_on_login(self.user)
        except AuthenticationFailed:
            raise
        except Exception:  # noqa: BLE001 — never let enforcement crash login for others
            revoked = False
        if revoked:
            raise AuthenticationFailed('Your portal access has ended. Please contact HR.', 'offboarded')
        return data


class SettingSerializer(serializers.ModelSerializer):
    class Meta:
        model = Setting
        fields = ['key', 'value']


class EmailDraftSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmailDraft
        fields = ['id', 'name', 'payload', 'created_by', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_by', 'created_at', 'updated_at']


class EmailSendLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmailSendLog
        fields = [
            'id', 'recipient_email', 'recipient_name', 'subject', 'status', 'error',
            'certificate_id', 'message_id', 'context', 'sent_by', 'sent_at',
        ]
        read_only_fields = fields
