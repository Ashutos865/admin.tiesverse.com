from rest_framework import serializers
from .models import Department, TeamMember, TeamMemberSocial, Event, EventSpeaker, EventRegistration, WebinarListing, TechProduct, Brand, MediaPost


class TechProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = TechProduct
        fields = '__all__'

class BrandSerializer(serializers.ModelSerializer):
    class Meta:
        model = Brand
        fields = '__all__'

class DepartmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = '__all__'

class TeamMemberSerializer(serializers.ModelSerializer):
    class Meta:
        model = TeamMember
        fields = '__all__'

class TeamMemberSocialSerializer(serializers.ModelSerializer):
    class Meta:
        model = TeamMemberSocial
        fields = '__all__'

def _clean_editorial(value, keys, limit):
    if not isinstance(value, list) or len(value) > limit:
        raise serializers.ValidationError(f'Enter at most {limit} items.')
    cleaned = []
    for item in value:
        if not isinstance(item, dict):
            raise serializers.ValidationError('Each item must be a text entry.')
        row = {key: str(item.get(key) or '').strip() for key in keys}
        if not any(row.values()):
            continue
        if keys[0] == 'question' and (not row['question'] or not row['answer']):
            raise serializers.ValidationError('Each public question needs an answer.')
        if keys[0] == 'text' and not row['text']:
            raise serializers.ValidationError('Each fact needs text.')
        if any(len(row[key]) > max_len for key, max_len in zip(keys, (500, 1500))):
            raise serializers.ValidationError('An entry is too long.')
        if 'source_url' in row and row['source_url']:
            serializers.URLField().run_validation(row['source_url'])
        cleaned.append(row)
    return cleaned


class EventSerializer(serializers.ModelSerializer):
    created_by_email = serializers.EmailField(read_only=True)

    def validate_public_faqs(self, value):
        return _clean_editorial(value, ('question', 'answer'), 12)

    def validate_interesting_facts(self, value):
        return _clean_editorial(value, ('text', 'source_url'), 12)

    class Meta:
        model = Event
        fields = '__all__'

class EventSpeakerSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventSpeaker
        fields = '__all__'

class EventRegistrationSerializer(serializers.ModelSerializer):
    created_by_email = serializers.EmailField(read_only=True)

    def validate_public_faqs(self, value):
        return _clean_editorial(value, ('question', 'answer'), 12)

    def validate_interesting_facts(self, value):
        return _clean_editorial(value, ('text', 'source_url'), 12)

    def validate(self, attrs):
        price = attrs.get('price', getattr(self.instance, 'price', 0)) or 0
        discount = attrs.get('recovery_discount_inr', getattr(self.instance, 'recovery_discount_inr', 0)) or 0
        kind = attrs.get('kind', getattr(self.instance, 'kind', 'webinar'))
        if discount and (kind != 'webinar' or not price or discount >= price):
            raise serializers.ValidationError({
                'recovery_discount_inr': 'Set a discount below the paid webinar price, or leave it at 0.'})
        start = attrs.get('start_date', getattr(self.instance, 'start_date', None))
        end = attrs.get('end_date', getattr(self.instance, 'end_date', None))
        if start and end and end < start:
            raise serializers.ValidationError({'end_date': 'The final day cannot precede the first day.'})
        # The Date field is visitor-facing text. When the actual day is moved
        # without editing that text, refresh it too so the website, mail and
        # reminder schedule cannot disagree about the day.
        dates_changed = (self.instance is None or
                         start != getattr(self.instance, 'start_date', None) or
                         end != getattr(self.instance, 'end_date', None))
        if dates_changed and start and 'date' not in attrs:
            if end and end > start:
                if end.year == start.year and end.month == start.month:
                    attrs['date'] = f'{start.day} and {end.day} {start:%B %Y}'
                else:
                    attrs['date'] = f'{start:%d %B %Y} and {end:%d %B %Y}'
            else:
                attrs['date'] = f'{start:%d %B %Y}'
        return attrs

    class Meta:
        model = EventRegistration
        fields = '__all__'

class WebinarListingSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebinarListing
        fields = '__all__'

class MediaPostSerializer(serializers.ModelSerializer):
    class Meta:
        model = MediaPost
        fields = '__all__'


# aliases for views that still use old names
ArticleSerializer = DepartmentSerializer
YouTubeVideoSerializer = TeamMemberSocialSerializer
WorkshopSerializer = EventRegistrationSerializer
GuestSerializer = EventSpeakerSerializer
