"""The Articles & Reports permissions shared by the UI, API and WordPress proxy."""

CAPABILITIES = (
    ('view_own', 'View own articles'), ('view_all', 'View all articles'),
    ('create_draft', 'Create drafts'), ('edit_own', 'Edit own articles'),
    ('edit_all', 'Edit all authors'), ('publish_own', 'Publish own articles'),
    ('publish_all', 'Publish all authors'), ('delete_own', 'Delete own articles'),
    ('delete_all', 'Delete all articles'), ('credit_any', 'Choose credited author'),
    ('send_subscribers', 'Email subscribers'),
    ('highlights', 'Homepage highlights'), ('ads', 'Advertising'),
    ('pages', 'Website pages'), ('media', 'Media library'),
    ('taxonomies', 'Categories and tags'), ('comments', 'Comments'),
    ('authors', 'Author profiles'), ('navigation', 'Website navigation'),
    ('blog_menu', 'Blog menu'),
)
CAP_KEYS = frozenset(key for key, _ in CAPABILITIES)
FULL_ACCESS = CAP_KEYS
LEGACY_DRAFT = frozenset({'view_all', 'create_draft', 'edit_own'})
LEGACY_PUBLISH = frozenset({'view_all', 'create_draft', 'edit_own', 'edit_all',
                             'publish_own', 'publish_all', 'delete_own', 'delete_all',
                             'media', 'taxonomies', 'send_subscribers'})
LEAD_ACCESS = LEGACY_PUBLISH | {'highlights', 'authors'}


def is_article_manager(user):
    if not user or not user.is_authenticated or not user.is_active:
        return False
    if user.is_superuser:
        return True
    from career_app import access
    return access._leads_content(access.get_member_for_user(user))


def can_manage_article_access(user):
    from accounts_app.account_status import account_access_allowed
    if not account_access_allowed(user):
        return False
    if is_article_manager(user):
        return True
    return bool(user.has_perm('accounts_app.can_delegate_permissions'))


def article_capabilities(user):
    if not user or not user.is_authenticated or not user.is_active:
        return set()
    from accounts_app.account_status import account_access_allowed
    if not account_access_allowed(user):
        return set()
    if user.is_superuser:
        return set(FULL_ACCESS)
    if is_article_manager(user):
        return set(LEAD_ACCESS)
    from .models import UserProfile
    saved = UserProfile.objects.filter(user_id=user.pk).values_list('article_capabilities', flat=True).first()
    if isinstance(saved, list):
        caps = set(saved) & CAP_KEYS
    elif user.has_perm('accounts_app.can_publish_articles'):
        caps = set(LEGACY_PUBLISH)
    elif user.has_perm('accounts_app.can_edit_articles'):
        caps = set(LEGACY_DRAFT)
    else:
        caps = set()
    if caps & {'create_draft', 'edit_own', 'publish_own', 'delete_own'}:
        caps.add('view_own')
    if caps & {'edit_all', 'publish_all', 'delete_all'}:
        caps.add('view_all')
    if caps & {'publish_own', 'publish_all'}:
        caps.add('create_draft')
    if 'publish_own' in caps:
        caps.add('edit_own')
    if 'publish_all' in caps:
        caps.add('edit_all')
    return caps


def article_tier(user):
    caps = article_capabilities(user)
    if caps & {'publish_own', 'publish_all'}:
        return 'full'
    if caps & {'create_draft', 'edit_own', 'edit_all'}:
        return 'draft'
    if caps & {'view_own', 'view_all'}:
        return 'view'
    return 'none'
