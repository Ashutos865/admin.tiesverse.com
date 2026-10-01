"""Bound anonymous profile discovery in a separate, time-limited process."""

import json
import re
import subprocess
import sys
from datetime import timezone as dt_timezone
from urllib.parse import urlparse

from .social_errors import SocialConfigError


def parse_username(value):
    value = str(value or '').strip()
    if '://' in value:
        parsed = urlparse(value)
        if (parsed.scheme != 'https' or parsed.hostname not in ('instagram.com', 'www.instagram.com')
                or parsed.username or parsed.port or parsed.query or parsed.fragment):
            raise ValueError('Enter an Instagram username or HTTPS profile URL.')
        value = parsed.path.strip('/')
    value = value.removeprefix('@').lower()
    if not re.fullmatch(r'[a-z0-9_][a-z0-9_.]{0,29}', value) or value in ('p', 'reel', 'reels', 'stories', 'explore'):
        raise ValueError('Enter a profile username, not a post URL.')
    return value


def _run(mode, identity, limit=25):
    try:
        result = subprocess.run(
            [sys.executable, '-m', 'content_app.social_public_source', mode, identity, str(limit)],
            capture_output=True, text=True, timeout=45, check=False,
        )
        if result.returncode or len(result.stdout) > 512_000:
            raise SocialConfigError('Instagram public access failed. The profile may need login, be private, or be rate limited. Use an official API connection or retry later.')
        return json.loads(result.stdout)
    except (subprocess.TimeoutExpired, ValueError) as exc:
        raise SocialConfigError('Instagram public access timed out or returned invalid data. Retry later or connect the official API.') from exc


def list_public_posts(username):
    return _run('profile', parse_username(username))


def public_media_detail(shortcode, account):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', shortcode):
        raise ValueError('Invalid Instagram post shortcode.')
    data = _run('post', shortcode)
    if str(data.get('owner_id')) != account.provider_id:
        raise SocialConfigError('Instagram post owner does not match this route.')
    return data['detail']


def _post_data(post, *, details=False):
    kind = {'GraphImage': 'IMAGE', 'GraphVideo': 'VIDEO', 'GraphSidecar': 'CAROUSEL_ALBUM'}.get(post.typename)
    value = {'id': str(post.mediaid), 'caption': post.caption or '', 'media_type': kind,
             'permalink': f'https://www.instagram.com/p/{post.shortcode}/',
             'timestamp': post.date_utc.replace(tzinfo=dt_timezone.utc).isoformat(),
             'owner_id': str(post.owner_id)}
    if details:
        detail = {'media_type': kind}
        if kind == 'CAROUSEL_ALBUM':
            detail['children'] = {'data': [
                {'media_type': 'VIDEO' if node.is_video else 'IMAGE',
                 'media_url': node.video_url if node.is_video else node.display_url}
                for node in post.get_sidecar_nodes()]}
        else:
            detail['media_url'] = post.video_url if kind == 'VIDEO' else post.url
        value['detail'] = detail
    return value


def main():
    import instaloader
    from itertools import islice

    mode, identity, count = sys.argv[1:4]
    loader = instaloader.Instaloader(quiet=True, sleep=False, max_connection_attempts=1,
                                     request_timeout=12, iphone_support=False,
                                     fatal_status_codes=[401, 403, 429])
    try:
        if mode == 'profile':
            profile = instaloader.Profile.from_username(loader.context, parse_username(identity))
            if profile.is_private:
                raise ValueError('Private profiles are unavailable to anonymous discovery.')
            result = {'profile_id': str(profile.userid), 'username': profile.username,
                      'data': [_post_data(post) for post in islice(profile.get_posts(), min(25, int(count)))]}
        elif mode == 'post':
            result = _post_data(instaloader.Post.from_shortcode(loader.context, identity), details=True)
        else:
            raise ValueError('Invalid source operation.')
        print(json.dumps(result))
    finally:
        loader.close()


if __name__ == '__main__':
    try:
        main()
    except Exception:
        sys.exit(1)
