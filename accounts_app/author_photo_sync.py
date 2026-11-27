"""Keep WordPress author photos aligned with saved portal profile avatars."""

import logging

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models.signals import post_save, pre_save

from .models import UserProfile


logger = logging.getLogger(__name__)


def _before_profile_save(sender, instance, using, update_fields, **kwargs):
    if update_fields is not None and 'avatar_url' not in update_fields:
        instance._author_photo_changed = False
        return
    previous = (sender.objects.using(using).filter(pk=instance.pk)
                .values_list('avatar_url', flat=True).first()) if instance.pk else None
    instance._author_photo_changed = previous != instance.avatar_url


def _after_profile_save(sender, instance, using, **kwargs):
    if not getattr(instance, '_author_photo_changed', False):
        return
    user_id, avatar_url = instance.user_id, instance.avatar_url

    def sync():
        from config.wordpress_authors import AuthorError, sync_author_photo

        user = User.objects.using(using).select_related('profile').filter(pk=user_id).first()
        if not user or user.profile.avatar_url != avatar_url:
            return
        try:
            sync_author_photo(user)
        except AuthorError as exc:
            logger.warning('Author photo sync skipped for user %s: %s', user_id, exc)

    transaction.on_commit(sync, using=using)


def connect_signals():
    pre_save.connect(_before_profile_save, sender=UserProfile,
                     dispatch_uid='ties_author_photo_before_save')
    post_save.connect(_after_profile_save, sender=UserProfile,
                      dispatch_uid='ties_author_photo_after_save')
