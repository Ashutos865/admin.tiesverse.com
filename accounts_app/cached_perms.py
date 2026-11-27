"""Permissions answered from Redis instead of SQLite, without ever being stale.

Every authenticated panel request checks permissions, and the answer for a
given user changes perhaps once a week. The stock ModelBackend memoises only
within a single request, so each request pays the group/permission queries
again. Here the full permission set is kept in Redis for five minutes — and
the moment an admin changes anything that could affect it (group membership,
a group's permissions, a user's own permissions or flags), the affected keys
are deleted, so a revocation still lands in milliseconds, not minutes.

Wired in settings.AUTHENTICATION_BACKENDS; signals connect in
AccountsAppConfig.ready().
"""
from django.contrib.auth.backends import ModelBackend
from django.core.cache import cache

TTL = 300          # the backstop; signals below do the real freshness work
_VER = 'v1'        # bump when the stored shape changes


def _key(user_id):
    return f'perm:{_VER}:{user_id}'


def flush_user(user_id):
    cache.delete(_key(user_id))


def flush_users(user_ids):
    cache.delete_many([_key(u) for u in user_ids])


class CachedPermissionsMixin:
    """get_all_permissions via Redis; everything else untouched."""

    def get_all_permissions(self, user_obj, obj=None):
        if obj is not None or not user_obj.is_active or user_obj.is_anonymous or not user_obj.pk:
            return super().get_all_permissions(user_obj, obj)
        # One Redis round-trip per request, not one per has_perm call.
        memo = getattr(user_obj, '_ties_perm_memo', None)
        if memo is not None:
            return memo
        perms = cache.get(_key(user_obj.pk))
        if perms is None:
            perms = sorted(super().get_all_permissions(user_obj, obj))
            cache.set(_key(user_obj.pk), perms, TTL)
        result = frozenset(perms)
        user_obj._ties_perm_memo = result
        return result


class CachedModelBackend(CachedPermissionsMixin, ModelBackend):
    """Drop-in for django.contrib.auth.backends.ModelBackend."""


# ── Invalidation: any write that could change an answer deletes the keys ─────
# Receivers live at module level ON PURPOSE: Django signals hold receivers by
# weak reference, so a function defined inside connect_signals() is collected
# as soon as it returns and silently never fires again. This exact bug shipped
# in the first version of this file and was caught by the invalidation test.

def _user_groups_changed(sender, instance, action, pk_set, reverse, **kw):
    if action not in ('post_add', 'post_remove', 'post_clear'):
        return
    if reverse:          # group.user_set.add(...) — pk_set holds user ids
        flush_users(pk_set or [])
    else:                # user.groups.add(...) — instance is the user
        flush_user(instance.pk)


def _group_perms_changed(sender, instance, action, pk_set, reverse, **kw):
    if action not in ('post_add', 'post_remove', 'post_clear'):
        return
    from django.contrib.auth.models import User
    # A group's permission set changed: every member's answer changed.
    groups = list(pk_set or []) if reverse else [instance.pk]
    ids = User.objects.filter(groups__in=groups).values_list('id', flat=True)
    flush_users(list(ids))


def _user_saved(sender, instance, **kw):
    # is_active / is_superuser flips change the whole answer — for the mail
    # gate too, whose 'admin' tier keys off is_superuser.
    flush_user(instance.pk)
    cache.delete(f'gate:mail:v1:{instance.pk}')


def _group_deleting(sender, instance, **kw):
    ids = list(instance.user_set.values_list('id', flat=True))
    flush_users(ids)


def _flush_mail_gate_for(user_ids):
    cache.delete_many([f'gate:mail:v1:{u}' for u in user_ids if u])


def _mailbox_grant_changed(sender, instance, **kw):
    # A grant appearing or disappearing changes exactly one user's answer.
    _flush_mail_gate_for([instance.user_id])


def _mail_admin_changed(sender, instance, **kw):
    _flush_mail_gate_for([instance.user_id])


def _mailbox_changed(sender, instance, **kw):
    # A mailbox created/renamed/deactivated affects its owner and everyone
    # granted access to it.
    ids = [getattr(instance, 'user_id', None)]
    try:
        ids += list(instance.grants.values_list('user_id', flat=True))
    except Exception:  # noqa: BLE001 — a deleted box may have no grants left
        pass
    _flush_mail_gate_for(ids)


def connect_signals():
    from django.contrib.auth.models import Group, User
    from django.db.models.signals import m2m_changed, post_delete, post_save, pre_delete

    m2m_changed.connect(_user_groups_changed, sender=User.groups.through,
                        dispatch_uid='ties_perms_user_groups')
    m2m_changed.connect(_user_groups_changed, sender=User.user_permissions.through,
                        dispatch_uid='ties_perms_user_perms')
    m2m_changed.connect(_group_perms_changed, sender=Group.permissions.through,
                        dispatch_uid='ties_perms_group_perms')
    post_save.connect(_user_saved, sender=User, dispatch_uid='ties_perms_user_save')
    pre_delete.connect(_group_deleting, sender=Group, dispatch_uid='ties_perms_group_del')

    # Mail-gate: a grant, admin row, or mailbox change lands IMMEDIATELY,
    # closing the "up to 2 minutes" window the 120 s TTL alone would leave.
    # The TTL stays as the backstop.
    try:
        from mail_app.models import Mailbox, MailboxGrant, MailAdmin
        for model, fn, uid in ((MailboxGrant, _mailbox_grant_changed, 'grant'),
                               (MailAdmin, _mail_admin_changed, 'mailadmin'),
                               (Mailbox, _mailbox_changed, 'mailbox')):
            post_save.connect(fn, sender=model, dispatch_uid=f'ties_gate_{uid}_save')
            post_delete.connect(fn, sender=model, dispatch_uid=f'ties_gate_{uid}_del')
    except Exception:  # noqa: BLE001 — mail app being absent must not break auth
        pass
