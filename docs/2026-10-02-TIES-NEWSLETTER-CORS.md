# TIES newsroom newsletter origin

`https://ties.tiesverse.com/` now posts newsletter subscriptions to the
existing `POST /api/mail/subscribe/` endpoint at `admin.tiesverse.com`.
`config/settings.py` therefore includes the WordPress newsroom origin in
`CORS_ALLOWED_ORIGINS`. The endpoint, contact model, welcome email and
unsubscribe behavior are unchanged.

The production settings file was backed up before the scoped origin edit at
`/opt/admin/.ops/20261002-ties-newsletter-cors/settings.before.py`.
`manage.py check` passed before and after deployment. A public preflight
returned HTTP 200 and `access-control-allow-origin:
https://ties.tiesverse.com`. Browser tests mocked the subscription response;
they did not create a contact or send a welcome email.

For a rollback, remove this single origin from production settings, restart
`tiesverse-admin`, and verify the service health. The matching WordPress form
integration would then need to be removed or redirected in the same release.
