"""Free-model-only metadata generation with bounded requests and daily usage."""

import json
from datetime import timedelta

import requests
from django.db import transaction
from django.utils import timezone

from .models import SocialAutomationConfig
from .social_connections import unseal
from .social_errors import SocialConfigError
from .social_prompts import DEFAULT_METADATA_PROMPT

OPENROUTER = 'https://openrouter.ai/api/v1'


class MetadataRetry(SocialConfigError):
    def __init__(self, message, delay=900):
        super().__init__(message)
        self.retry_at = timezone.now() + timedelta(seconds=delay)


def validate_metadata(value):
    if not isinstance(value, dict) or not isinstance(value.get('needs_review'), bool):
        raise ValueError('AI must return a JSON object with needs_review.')
    if value['needs_review']:
        return {'needs_review': True, 'review_reason': str(value.get('review_reason') or 'Add a one-line visual summary.')[:300]}
    title = value.get('title')
    description = value.get('description')
    if (not isinstance(title, str) or not title.strip() or len(title) >= 60
            or not isinstance(description, str) or len(description.encode('utf-8')) > 4000):
        raise ValueError('AI title or description exceeds the configured limits.')
    alternate = value.get('alternate_titles', [])
    tags = value.get('tags', [])
    hashtags = value.get('hashtags', [])
    if (not isinstance(alternate, list) or len(alternate) != 2
            or any(not isinstance(item, str) or not item.strip() or len(item) >= 60 for item in alternate)):
        raise ValueError('AI must return two short alternate titles.')
    if (not isinstance(tags, list) or not 1 <= len(tags) <= 20
            or any(not isinstance(tag, str) or not tag.strip() or len(tag) > 100 for tag in tags)
            or sum(len(tag) + (2 if ' ' in tag else 0) for tag in tags) + len(tags) - 1 > 500):
        raise ValueError('AI tags exceed YouTube limits.')
    if (not isinstance(hashtags, list) or not 1 <= len(hashtags) <= 5
            or any(not isinstance(tag, str) or not tag.startswith('#') or len(tag) > 60
                   or any(char.isspace() for char in tag) for tag in hashtags)):
        raise ValueError('AI must return up to five relevant hashtags.')
    comment = value.get('first_comment', '')
    if not isinstance(comment, str) or len(comment) > 1000:
        raise ValueError('AI first comment is too long.')
    if any('<' in text or '>' in text for text in [title, description, comment, *alternate, *tags, *hashtags]):
        raise ValueError('AI metadata contains unsupported characters.')
    return {'needs_review': False, 'title': title.strip(), 'description': description.strip(),
            'alternate_titles': alternate, 'tags': list(dict.fromkeys(tags)),
            'hashtags': list(dict.fromkeys(hashtags)), 'first_comment': comment.strip()}


def _reserve_request():
    with transaction.atomic(using='turso_db'):
        cfg = SocialAutomationConfig.objects.get(pk=1)
        today = timezone.now().date()
        if cfg.ai_usage_date != today:
            cfg.ai_usage_date, cfg.ai_usage_count = today, 0
        if cfg.ai_usage_count >= cfg.ai_daily_limit:
            tomorrow = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
            raise MetadataRetry('Daily AI request cap reached. Waiting until tomorrow.',
                                int((tomorrow - timezone.now()).total_seconds()) + 1)
        cfg.ai_usage_count += 1
        cfg.save(update_fields=['ai_usage_date', 'ai_usage_count', 'updated_at'])


def generate_metadata(publication):
    cfg = SocialAutomationConfig.objects.filter(pk=1).first()
    if not cfg or not cfg.ai_key_encrypted:
        raise SocialConfigError('Save an OpenRouter API key in Automation settings.')
    model = cfg.ai_model
    if model != 'openrouter/free' and not model.endswith(':free'):
        raise SocialConfigError('Only the free router or a :free model is allowed.')
    key = unseal(cfg.ai_key_encrypted)
    headers = {'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}
    _reserve_request()
    try:
        if model != 'openrouter/free':
            catalog = requests.get(OPENROUTER + '/models', timeout=(5, 20))
            catalog.raise_for_status()
            match = next((row for row in catalog.json().get('data', []) if row.get('id') == model), None)
            pricing = (match or {}).get('pricing', {})
            if not pricing or any(float(price) != 0 for price in pricing.values()):
                raise SocialConfigError('This model is unavailable or has a nonzero price. Choose a free model.')
        payload = {
            'model': model, 'max_tokens': 1800, 'temperature': 0.5,
            'messages': [
                {'role': 'system', 'content': cfg.system_prompt or DEFAULT_METADATA_PROMPT},
                {'role': 'user', 'content': json.dumps({
                    'caption': publication.instagram_caption[:10000],
                    'visual_context': publication.media_summary[:2000],
                    'media_type': publication.media_type,
                    'niche_and_voice': publication.route.editorial_context[:2000] if publication.route else '',
                })},
            ],
        }
        response = requests.post(OPENROUTER + '/chat/completions', headers=headers,
                                 json=payload, timeout=(5, 45))
        if response.status_code in (402, 429) or response.status_code >= 500:
            raise MetadataRetry('Free AI capacity is unavailable. The post is waiting; no paid model was requested.')
        if response.status_code in (401, 403):
            raise SocialConfigError('OpenRouter rejected the key. Update it in Automation settings.')
        response.raise_for_status()
        if len(response.content) > 100000:
            raise ValueError('AI response exceeds the size limit.')
        content = response.json()['choices'][0]['message']['content'].strip()
        if content.startswith('```'):
            lines = content.splitlines()
            content = '\n'.join(lines[1:-1])
        return validate_metadata(json.loads(content))
    except requests.RequestException as exc:
        raise MetadataRetry('AI request failed. Waiting before retrying.') from exc
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise SocialConfigError('AI returned invalid metadata. Add context or change the prompt/model, then generate again.') from exc
