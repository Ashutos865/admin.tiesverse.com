from django.apps import AppConfig


class AccountsAppConfig(AppConfig):
    name = 'accounts_app'

    def ready(self):
        # Permission cache invalidation (see cached_perms.py): connected here
        # so a group/permission edit clears the affected Redis keys instantly.
        from . import cached_perms
        cached_perms.connect_signals()
        from . import author_photo_sync
        author_photo_sync.connect_signals()
