from datetime import date, timedelta
import json
import re

from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view, parser_classes, permission_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny, BasePermission, DjangoModelPermissions, IsAuthenticated
from rest_framework.response import Response

from career_app import cloudflare_proxy
from career_app.providers import ProviderError, R2Storage

from .models import (
    HRCertificate, InternVolunteer, OfferLetterLog, OfferTemplate,
    RecruitmentCandidate,
)
from .serializers import (
    HRCertificateSerializer, InternVolunteerSerializer, OfferLetterLogSerializer,
    OfferTemplateSerializer, RecruitmentCandidateSerializer,
)
from . import cloudflare_store
from .email import send_document_request_email


class HRModelPermissions(DjangoModelPermissions):
    perms_map = {
        'GET': ['%(app_label)s.view_%(model_name)s'],
        'OPTIONS': [], 'HEAD': [],
        'POST': ['%(app_label)s.add_%(model_name)s'],
        'PUT': ['%(app_label)s.change_%(model_name)s'],
        'PATCH': ['%(app_label)s.change_%(model_name)s'],
        'DELETE': ['%(app_label)s.delete_%(model_name)s'],
    }


class HRAdministrator(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_superuser)


class SearchableModelViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated, HRModelPermissions]
    search_fields = ()

    def get_queryset(self):
        queryset = super().get_queryset()
        search = self.request.query_params.get('search', '').strip()
        if search and self.search_fields:
            query = Q()
            for field in self.search_fields:
                query |= Q(**{f'{field}__icontains': search})
            queryset = queryset.filter(query)
        return queryset


class RecruitmentCandidateViewSet(SearchableModelViewSet):
    queryset = RecruitmentCandidate.objects.all()
    serializer_class = RecruitmentCandidateSerializer
    search_fields = ('full_name', 'email', 'position', 'department')

    def get_queryset(self):
        queryset = super().get_queryset()
        stage = self.request.query_params.get('stage')
        return queryset.filter(stage=stage) if stage else queryset

    @action(detail=False, methods=['post'], url_path='import-career')
    def import_career(self, request):
        candidates = cloudflare_proxy.get_candidates()
        if candidates is None:
            return Response({'detail': 'Hosted career database is unavailable.'}, status=503)
        created = updated = 0
        for row in candidates:
            external_id = str(row.get('id') or row.get('row_index') or '').strip()
            name = ' '.join(filter(None, [row.get('first_name'), row.get('last_name')])).strip()
            name = name or row.get('name') or row.get('applicant_name') or 'Candidate'
            decision = str(row.get('final_decision') or '').lower()
            interview = str(row.get('interview_status') or '').lower()
            stage = 'applied'
            if decision in {'selected', 'accepted', 'hired'}:
                stage = 'selected'
            elif decision == 'rejected':
                stage = 'rejected'
            elif interview and interview not in {'pending', 'not scheduled'}:
                stage = 'interview'
            defaults = {
                'full_name': name,
                'email': row.get('email') or '',
                'phone': row.get('phone') or '',
                'position': row.get('roles') or row.get('role') or 'Unassigned',
                'department': row.get('department') or '',
                'source': 'Career application',
                'stage': stage,
                'assigned_to': row.get('interviewer') or '',
                'notes': row.get('remarks') or '',
            }
            if external_id:
                _, was_created = RecruitmentCandidate.objects.update_or_create(
                    external_application_id=external_id, defaults=defaults
                )
            else:
                _, was_created = RecruitmentCandidate.objects.update_or_create(
                    email=defaults['email'], position=defaults['position'], defaults=defaults
                )
            created += int(was_created)
            updated += int(not was_created)
        return Response({'created': created, 'updated': updated, 'total': len(candidates)})

    @action(detail=True, methods=['post'], url_path='send-document-link')
    def send_document_link(self, request, pk=None):
        candidate = self.get_object()
        phase = request.data.get('phase')
        if phase not in {'pre_joining', 'post_joining'}:
            return Response({'detail': 'phase must be pre_joining or post_joining'}, status=400)
        requirements = request.data.get('requirements') or [
            'CV / Resume', 'Aadhaar Card', 'College ID', 'PAN Card',
            '10th Marksheet', '12th Marksheet', 'Degree Certificate',
            'Bank Details', 'Photo',
        ]
        expires = timezone.now() + timedelta(days=7)
        request_id, token = cloudflare_store.create_document_request(
            candidate, phase, requirements, expires.isoformat()
        )
        from django.conf import settings
        upload_url = f'{settings.FRONTEND_PUBLIC_URL}/candidate-documents/{token}'
        emailed = send_document_request_email(
            candidate.full_name, candidate.email, phase, upload_url
        )
        return Response({
            'request_id': request_id, 'phase': phase, 'emailed': emailed,
            'upload_url': upload_url,
            'message': 'Document request email sent.' if emailed else
                       'Secure link created. Email delivery is not configured or failed.',
        })


class InternVolunteerViewSet(SearchableModelViewSet):
    queryset = InternVolunteer.objects.all()
    serializer_class = InternVolunteerSerializer
    search_fields = ('full_name', 'email', 'role', 'department', 'supervisor')


class HRCertificateViewSet(SearchableModelViewSet):
    queryset = HRCertificate.objects.all()
    serializer_class = HRCertificateSerializer
    search_fields = ('certificate_number', 'holder_name', 'holder_email', 'title')

    def list(self, request, *args, **kwargs):
        local = self.filter_queryset(self.get_queryset())
        records = list(self.get_serializer(local, many=True).data)
        try:
            generated = cloudflare_store.certificate_rows()
            search = request.query_params.get('search', '').lower().strip()
            for item in generated:
                normalized = {
                    'id': f"generator:{item.get('id')}",
                    'certificate_number': item.get('certificate_id') or '',
                    'holder_name': item.get('person_name') or '',
                    'holder_email': item.get('person_email') or '',
                    'category': item.get('category') or item.get('source_type') or 'other',
                    'title': item.get('subject_title') or '',
                    'issue_date': str(item.get('created_at') or '')[:10],
                    'expiry_date': None,
                    'status': 'valid',
                    'source_record_type': item.get('source_type') or '',
                    'source_record_id': item.get('source_ref') or '',
                    'document_url': '',
                    'notes': f"Generated with {item.get('template_name') or 'certificate template'}",
                    'source_system': 'certificate_generator',
                    'created_at': item.get('created_at') or '',
                    'updated_at': item.get('updated_at') or '',
                }
                haystack = ' '.join(str(v) for v in normalized.values()).lower()
                if not search or search in haystack:
                    records.append(normalized)
        except Exception:
            pass
        records.sort(key=lambda item: item.get('created_at') or item.get('issue_date') or '', reverse=True)
        return Response(records)


class OfferTemplateViewSet(SearchableModelViewSet):
    queryset = OfferTemplate.objects.all()
    serializer_class = OfferTemplateSerializer
    search_fields = ('name', 'subject', 'offer_type')


class OfferLetterLogViewSet(SearchableModelViewSet):
    queryset = OfferLetterLog.objects.select_related('candidate', 'template')
    serializer_class = OfferLetterLogSerializer
    search_fields = ('candidate_name', 'candidate_email', 'role', 'department')

    def perform_update(self, serializer):
        offer = serializer.save()
        if offer.candidate and offer.status in {'sent', 'accepted'}:
            offer.candidate.stage = 'offer_sent' if offer.status == 'sent' else 'offer_accepted'
            offer.candidate.save(update_fields=['stage', 'updated_at'])

    @action(detail=True, methods=['post'])
    def mark_sent(self, request, pk=None):
        offer = self.get_object()
        offer.status = 'sent'
        offer.sent_at = timezone.now()
        offer.save(update_fields=['status', 'sent_at', 'updated_at'])
        if offer.candidate:
            offer.candidate.stage = 'offer_sent'
            offer.candidate.save(update_fields=['stage', 'updated_at'])
        return Response(self.get_serializer(offer).data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dashboard(request):
    if not request.user.is_superuser and not request.user.has_perm('hr_app.view_recruitmentcandidate'):
        return Response({'detail': 'HR access is required.'}, status=403)
    recruitment = dict(
        RecruitmentCandidate.objects.values_list('stage').annotate(total=Count('id'))
    )
    intern_counts = dict(InternVolunteer.objects.values_list('status').annotate(total=Count('id')))
    generator_count = 0
    try:
        from career_app.cloudflare_proxy import _query
        rows = _query('SELECT COUNT(*) AS total FROM hr_certificate_records')
        generator_count = int(rows[0]['total']) if rows else 0
    except Exception:
        pass
    return Response({
        'recruitment_total': RecruitmentCandidate.objects.count(),
        'recruitment_by_stage': recruitment,
        'active_interns_volunteers': intern_counts.get('active', 0),
        'intern_volunteer_total': InternVolunteer.objects.count(),
        'certificates_total': HRCertificate.objects.count() + generator_count,
        'offers_open': OfferLetterLog.objects.exclude(
            status__in=['accepted', 'declined', 'expired', 'revoked']
        ).count(),
        'joining_this_month': RecruitmentCandidate.objects.filter(
            joining_date__year=date.today().year, joining_date__month=date.today().month
        ).count(),
    })


@api_view(['GET', 'POST'])
@permission_classes([HRAdministrator])
def policies(request):
    if request.method == 'GET':
        return Response(cloudflare_store.policy_rows())
    if not request.data.get('policy_name'):
        return Response({'detail': 'Policy name is required.'}, status=400)
    policy_id = cloudflare_store.save_policy(dict(request.data))
    row = next((item for item in cloudflare_store.policy_rows() if item['policy_id'] == policy_id), None)
    return Response(row, status=201)


@api_view(['PATCH', 'DELETE'])
@permission_classes([HRAdministrator])
def policy_detail(request, policy_id):
    if request.method == 'DELETE':
        cloudflare_store.delete_policy(policy_id)
        return Response(status=204)
    existing = next((item for item in cloudflare_store.policy_rows() if item['policy_id'] == policy_id), None)
    if not existing:
        return Response({'detail': 'Policy not found.'}, status=404)
    payload = {**existing, **dict(request.data)}
    cloudflare_store.save_policy(payload, policy_id)
    return Response(next(item for item in cloudflare_store.policy_rows() if item['policy_id'] == policy_id))


@api_view(['GET'])
@permission_classes([HRAdministrator])
def mail_templates(request):
    return Response(cloudflare_store.mail_template_rows())


@api_view(['PATCH'])
@permission_classes([HRAdministrator])
def mail_template_detail(request, template_key):
    if template_key not in {'pre_joining', 'post_joining'}:
        return Response({'detail': 'Unknown mail template.'}, status=404)
    required = ['name', 'subject', 'heading', 'body', 'button_text']
    missing = [field for field in required if not str(request.data.get(field) or '').strip()]
    if missing:
        return Response({'detail': f"Missing: {', '.join(missing)}"}, status=400)
    if request.data.get('html_mode') and not str(request.data.get('custom_html') or '').strip():
        return Response({'detail': 'Custom HTML is required when HTML mode is enabled.'}, status=400)
    for field in ['primary_color', 'background_color', 'card_color', 'text_color', 'button_text_color']:
        value = str(request.data.get(field) or '')
        if value and not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
            return Response({'detail': f'{field} must be a six-digit hex color.'}, status=400)
    return Response(cloudflare_store.save_mail_template(template_key, dict(request.data)))


@api_view(['GET'])
@permission_classes([AllowAny])
def public_document_request(request, token):
    record = cloudflare_store.request_by_token(token)
    if not record:
        return Response({'detail': 'This upload link is invalid.'}, status=404)
    if record.get('status') in {'expired', 'cancelled'} or record.get('expires_at', '') < timezone.now().isoformat():
        return Response({'detail': 'This upload link has expired.'}, status=410)
    return Response({
        'candidate_name': record['candidate_name'], 'phase': record['phase'],
        'requirements': record['requirements'], 'status': record['status'],
        'documents': record['documents'], 'expires_at': record['expires_at'],
    })


@api_view(['POST'])
@permission_classes([AllowAny])
@parser_classes([MultiPartParser])
def public_document_upload(request, token):
    record = cloudflare_store.request_by_token(token)
    if not record:
        return Response({'detail': 'This upload link is invalid.'}, status=404)
    if record.get('status') in {'expired', 'cancelled'} or record.get('expires_at', '') < timezone.now().isoformat():
        return Response({'detail': 'This upload link has expired.'}, status=410)
    if record.get('status') == 'submitted':
        return Response({'detail': 'These documents have already been submitted.'}, status=409)
    upload = request.FILES.get('file')
    document_type = str(request.data.get('document_type') or '').strip()
    if not upload or document_type not in record['requirements']:
        return Response({'detail': 'Select a required document type and file.'}, status=400)
    if upload.size > 10 * 1024 * 1024:
        return Response({'detail': 'Files must be 10 MB or smaller.'}, status=400)
    allowed = {'application/pdf', 'image/jpeg', 'image/png', 'image/webp'}
    if upload.content_type not in allowed:
        return Response({'detail': 'Only PDF, JPG, PNG, and WebP files are accepted.'}, status=400)
    safe_name = re.sub(r'[^A-Za-z0-9._-]+', '-', upload.name).strip('-')
    doc_slug = cloudflare_store.slugify(document_type)
    upload_stamp = timezone.now().strftime('%Y%m%d%H%M%S%f')
    key = f"hr-documents/{record['candidate_id']}/{record['id']}/{doc_slug}-{upload_stamp}-{safe_name}"
    try:
        R2Storage().put_object(key, upload.read(), upload.content_type)
    except ProviderError as exc:
        return Response({'detail': str(exc)}, status=503)
    document_id = cloudflare_store.save_candidate_document(
        record['id'], record['candidate_id'], document_type, upload.name,
        upload.content_type, upload.size, key,
    )
    return Response({'id': document_id, 'document_type': document_type, 'filename': upload.name}, status=201)


@api_view(['POST'])
@permission_classes([AllowAny])
def public_document_submit(request, token):
    record = cloudflare_store.request_by_token(token)
    if not record:
        return Response({'detail': 'This upload link is invalid.'}, status=404)
    if record.get('status') in {'expired', 'cancelled'} or record.get('expires_at', '') < timezone.now().isoformat():
        return Response({'detail': 'This upload link has expired.'}, status=410)
    if record.get('status') == 'submitted':
        return Response({'status': 'submitted'})
    uploaded = {item['document_type'] for item in record.get('documents', [])}
    missing = [item for item in record.get('requirements', []) if item not in uploaded]
    if missing:
        return Response(
            {'detail': 'Upload all required documents before submitting.', 'missing': missing},
            status=400,
        )
    cloudflare_store.mark_request_submitted(record['id'])
    return Response({'status': 'submitted'})
