"""Invalidation for the cached members list (OnboardingListView).

The list is cached for 30 seconds per permission scope. That is short, but an
HR edit must show up *immediately* — a colleague reading a stale department or
a stale verification status is worse than a slow page.

Rather than clearing the cache at each of the ~67 places that write to these
models, this listens for the write itself. A signal cannot be forgotten by the
next person who adds a save() somewhere new.

Three models feed the list, so all three clear it:
  OnboardingSubmission — the rows themselves
  MemberAccount        — drives has_account / account_username
  UserProfile          — drives avatar_url

The keys are `onbl:v1:<scope>:<member id>`. There is no wildcard delete in
Django's cache API, so a generation counter is used instead: bumping it makes
every existing key unreachable in one write, which is both cheaper and safer
than trying to enumerate who is affected. Getting that enumeration wrong would
leave someone looking at stale data.
"""
from django.core.cache import cache

GEN_KEY = 'onbl:gen'


def generation():
    """Current cache generation. Starts at 1; never expires."""
    g = cache.get(GEN_KEY)
    if g is None:
        cache.set(GEN_KEY, 1, None)
        return 1
    return g


def bump(*_args, **_kwargs):
    """Retire every cached list. Safe to call from any signal, any thread."""
    try:
        # incr() is atomic where the backend supports it, so two simultaneous
        # edits cannot both read 4 and both write 5.
        cache.incr(GEN_KEY)
    except ValueError:
        # Key missing or evicted — set it to a fresh value. Anything already
        # cached under the old generation is unreachable either way.
        cache.set(GEN_KEY, 1, None)
    except Exception:  # noqa: BLE001
        # A cache failure must never break a save. Worst case the list stays
        # cached for its remaining seconds.
        pass


def connect_signals():
    from django.db.models.signals import post_delete, post_save

    from .models import MemberAccount, OnboardingSubmission

    for model in (OnboardingSubmission, MemberAccount):
        post_save.connect(bump, sender=model,
                          dispatch_uid=f'onbl_bump_save_{model.__name__}')
        post_delete.connect(bump, sender=model,
                            dispatch_uid=f'onbl_bump_del_{model.__name__}')

    # UserProfile lives in accounts_app (the default database) and supplies the
    # avatar. Imported inside the function so app loading order cannot bite.
    try:
        from accounts_app.models import UserProfile
        post_save.connect(bump, sender=UserProfile,
                          dispatch_uid='onbl_bump_save_UserProfile')
        post_delete.connect(bump, sender=UserProfile,
                            dispatch_uid='onbl_bump_del_UserProfile')
    except Exception:  # noqa: BLE001 — avatars simply refresh on the 30s expiry
        pass
