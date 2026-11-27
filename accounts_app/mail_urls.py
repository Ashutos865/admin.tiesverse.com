"""Public mail routes: unsubscribe, resubscribe, and the staff status toggle.

Kept apart from accounts_app.urls because these are printed in email and read
by recipients — a short, neutral path that gives nothing away about the admin
application serving it.
"""
from django.urls import path

from .announce import announce
from .clicks import click, engagement, open_pixel
from .newsletter import subscribe, subscribers
from .unsubscribe import (fix_contact_email, resubscribe,
                          set_contact_status, unsubscribe)

urlpatterns = [
    # The website's "Subscribe free" form (public) and the staff list of subscribers.
    path('subscribe/', subscribe, name='newsletter-subscribe'),
    path('subscribers/', subscribers, name='newsletter-subscribers'),
    # Announce one published item to the list (admin presses Broadcast).
    path('announce/', announce, name='newsletter-announce'),
    # Counting what a broadcast achieved, on our own domain rather than through
    # a tracking service that rewrites every link.
    path('c/', click, name='mail-click'),
    path('o.gif', open_pixel, name='mail-open'),
    path('engagement/', engagement, name='mail-engagement'),
    path('unsubscribe/<str:token>/', unsubscribe, name='unsubscribe'),
    path('resubscribe/<str:token>/', resubscribe, name='resubscribe'),
    path('contact-status/', set_contact_status, name='contact-status'),
    path('fix-email/', fix_contact_email, name='fix-email'),
]
