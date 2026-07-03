from datetime import date

from rest_framework import serializers

from .models import (
    HRCertificate, InternVolunteer, OfferLetterLog, OfferTemplate,
    RecruitmentCandidate,
)


class RecruitmentCandidateSerializer(serializers.ModelSerializer):
    class Meta:
        model = RecruitmentCandidate
        fields = '__all__'

    def validate_rating(self, value):
        if value is not None and not 1 <= value <= 5:
            raise serializers.ValidationError('Rating must be between 1 and 5.')
        return value


class InternVolunteerSerializer(serializers.ModelSerializer):
    class Meta:
        model = InternVolunteer
        fields = '__all__'

    def validate(self, attrs):
        start = attrs.get('start_date', getattr(self.instance, 'start_date', None))
        end = attrs.get('end_date', getattr(self.instance, 'end_date', None))
        if start and end and end < start:
            raise serializers.ValidationError({'end_date': 'End date cannot be before start date.'})
        return attrs

    def create(self, validated_data):
        instance = super().create(validated_data)
        self._sync_certificate(instance)
        return instance

    def update(self, instance, validated_data):
        instance = super().update(instance, validated_data)
        self._sync_certificate(instance)
        return instance

    @staticmethod
    def _sync_certificate(instance):
        if instance.certificate_status != 'issued' or not instance.certificate_number:
            return
        HRCertificate.objects.update_or_create(
            certificate_number=instance.certificate_number,
            defaults={
                'holder_name': instance.full_name,
                'holder_email': instance.email,
                'category': 'internship' if instance.kind == 'intern' else 'volunteer',
                'title': f'{instance.get_kind_display()} Certificate — {instance.role}',
                'issue_date': instance.end_date or date.today(),
                'status': 'valid',
                'source_record_type': instance.kind,
                'source_record_id': str(instance.id),
            },
        )


class HRCertificateSerializer(serializers.ModelSerializer):
    source_system = serializers.SerializerMethodField()

    class Meta:
        model = HRCertificate
        fields = '__all__'

    def get_source_system(self, obj):
        return 'hr'


class OfferTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = OfferTemplate
        fields = '__all__'


class OfferLetterLogSerializer(serializers.ModelSerializer):
    template_name = serializers.CharField(source='template.name', read_only=True)

    class Meta:
        model = OfferLetterLog
        fields = '__all__'

    def validate(self, attrs):
        candidate = attrs.get('candidate')
        if candidate:
            attrs.setdefault('candidate_name', candidate.full_name)
            attrs.setdefault('candidate_email', candidate.email)
            attrs.setdefault('role', candidate.position)
            attrs.setdefault('department', candidate.department)
        template = attrs.get('template')
        if template:
            replacements = {
                '{{candidate_name}}': attrs.get('candidate_name') or getattr(candidate, 'full_name', ''),
                '{{candidate_email}}': attrs.get('candidate_email') or getattr(candidate, 'email', ''),
                '{{role}}': attrs.get('role') or getattr(candidate, 'position', ''),
                '{{department}}': attrs.get('department') or getattr(candidate, 'department', ''),
                '{{joining_date}}': str(attrs.get('joining_date') or ''),
                '{{compensation}}': str(attrs.get('compensation') or ''),
                '{{currency}}': attrs.get('currency') or 'INR',
            }
            subject = attrs.get('subject') or template.subject
            body = attrs.get('body') or template.body_template
            terms = attrs.get('terms') or template.terms_template
            for placeholder, replacement in replacements.items():
                subject = subject.replace(placeholder, replacement)
                body = body.replace(placeholder, replacement)
                terms = terms.replace(placeholder, replacement)
            attrs.update(subject=subject, body=body, terms=terms)
        return attrs
