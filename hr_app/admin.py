from django.contrib import admin

from .models import (
    HRCertificate, InternVolunteer, OfferLetterLog, OfferTemplate,
    RecruitmentCandidate,
)

admin.site.register([
    RecruitmentCandidate, InternVolunteer, HRCertificate,
    OfferTemplate, OfferLetterLog,
])
