"""Public, one-time date-of-birth collection for verified members."""

from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .birth_date import parse_birth_date
from .birth_date_request import member_from_birth_date_token
from .models import OnboardingSubmission


NO_STORE = {'Cache-Control': 'no-store'}


def invalid_link():
    return Response({'error': 'This link is invalid or has expired.'}, status=404, headers=NO_STORE)


class MemberBirthDatePreviewView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'birth_date'

    def post(self, request):
        member = member_from_birth_date_token(request.data.get('token'))
        if member is None:
            return invalid_link()
        return Response({'name': member.candidate_name.strip()}, headers=NO_STORE)


class MemberBirthDateView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'birth_date'

    def post(self, request):
        token = request.data.get('token')
        if not isinstance(token, str) or len(token) > 512:
            return invalid_link()
        try:
            birth_date = parse_birth_date(request.data.get('date_of_birth'))
        except ValueError as exc:
            return Response({'error': str(exc)}, status=400, headers=NO_STORE)
        if birth_date is None:
            return Response({'error': 'Date of birth is required.'}, status=400, headers=NO_STORE)
        member = member_from_birth_date_token(token)
        if member is None:
            return invalid_link()
        changed = OnboardingSubmission.objects.filter(
            pk=member.pk, date_of_birth__isnull=True,
            status=OnboardingSubmission.STATUS_VERIFIED, account_status='ACTIVE',
        ).update(date_of_birth=birth_date)
        if not changed:
            return invalid_link()
        return Response({'status': 'saved'}, headers=NO_STORE)
