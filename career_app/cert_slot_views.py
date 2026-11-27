"""Certificate Automation — the Super Admin page behind it.

Which design each automated document uses, and whether that design would
actually produce a sendable certificate.

Superadmin only, and deliberately so. A certificate lands in somebody's
permanent professional record; the set of people who decide what it looks like
stays as small as it can be. HR issues documents, but does not choose the
designs.
"""
import logging

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import cert_slots
from .models import CertificateSlot

logger = logging.getLogger(__name__)


def _denied(request):
    """Superadmin only. Everyone else is told plainly, not shown a blank page."""
    if not getattr(request.user, 'is_superuser', False):
        return Response(
            {'error': 'Only a Super Admin can change certificate automation.'},
            status=403)
    return None


def _row(slot):
    return {
        'key': slot.key,
        'label': slot.label,
        'area': slot.area,
        'description': slot.description,
        'template_id': slot.template_id,
        'template_name': slot.template_name,
        'id_var': slot.id_var,
        'is_ready': slot.is_ready,
        'last_check_ok': slot.last_check_ok,
        'last_check_note': slot.last_check_note,
        'last_checked_at': slot.last_checked_at.isoformat() if slot.last_checked_at else '',
        'updated_by_name': slot.updated_by_name,
        'updated_at': slot.updated_at.isoformat() if slot.updated_at else '',
    }


class CertificateSlotListView(APIView):
    """GET — every automated certificate, and the designs available to choose."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        denied = _denied(request)
        if denied:
            return denied
        cert_slots.ensure_slots()

        # The designs the Certificate Studio holds. A failure here must not
        # blank the page: the chosen designs still matter, and the list is only
        # there to pick from.
        templates, tpl_error = [], ''
        try:
            from accounts_app.campaign_jobs import generator_list_templates
            for t in (generator_list_templates() or []):
                templates.append({'id': t.get('id') or t.get('_id') or '',
                                  'name': t.get('name') or t.get('title') or ''})
        except Exception as exc:  # noqa: BLE001
            tpl_error = f'The certificate designs could not be listed: {str(exc)[:160]}'
            logger.warning('certificate template list failed: %s', exc)

        return Response({
            'slots': [_row(s) for s in CertificateSlot.objects.all()],
            'templates': templates,
            'templates_error': tpl_error,
        })


class CertificateSlotUpdateView(APIView):
    """POST — choose the design for one document.

    The design is checked before it is saved. A design that would print a blank
    field, or that carries no certificate number, is refused here rather than
    discovered inside somebody's permanent record.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, key):
        denied = _denied(request)
        if denied:
            return denied
        cert_slots.ensure_slots()
        slot = CertificateSlot.objects.filter(key=key).first()
        if not slot:
            return Response({'error': 'No such certificate automation.'}, status=404)

        template_id = str(request.data.get('template_id') or '').strip()
        id_var = str(request.data.get('id_var') or '').strip()

        # Clearing a design is allowed: it turns the automation off rather than
        # leaving it pointed at something wrong.
        if not template_id:
            slot.template_id = ''
            slot.template_name = ''
            slot.id_var = ''
            slot.last_check_ok = None
            slot.last_check_note = ''
            slot.last_checked_at = None
            slot.updated_by_name = _actor(request)
            slot.save()
            return Response({'slot': _row(slot), 'message': f'{slot.label}: design cleared.'})

        spec = cert_slots.SLOT_BY_KEY.get(key, {})
        ok, note, detail = cert_slots.check_template(
            template_id, id_var, id_from_code=bool(spec.get('id_from_code')))
        if not ok and not request.data.get('force'):
            # Refused, with the reason, and nothing saved.
            return Response({
                'error': f'{slot.label}: this design cannot be used. {note}',
                'check': {'ok': False, 'note': note, 'detail': detail},
            }, status=400)

        slot.template_id = template_id
        slot.template_name = str(request.data.get('template_name') or detail.get('name') or '')[:200]
        slot.id_var = id_var
        slot.updated_by_name = _actor(request)
        slot.save()
        cert_slots.record_check(slot, ok, note)
        return Response({
            'slot': _row(slot),
            'check': {'ok': ok, 'note': note, 'detail': detail},
            'message': f'{slot.label}: design saved.',
        })


class CertificateSlotCheckView(APIView):
    """POST — run the render check for one document, and remember what it said."""
    permission_classes = [IsAuthenticated]

    def post(self, request, key):
        denied = _denied(request)
        if denied:
            return denied
        cert_slots.ensure_slots()
        slot = CertificateSlot.objects.filter(key=key).first()
        if not slot:
            return Response({'error': 'No such certificate automation.'}, status=404)

        # Check whatever is being considered, or what is already saved.
        template_id = str(request.data.get('template_id') or slot.template_id or '').strip()
        id_var = str(request.data.get('id_var') or slot.id_var or '').strip()
        spec = cert_slots.SLOT_BY_KEY.get(key, {})
        ok, note, detail = cert_slots.check_template(
            template_id, id_var, sample=request.data.get('sample') or None,
            id_from_code=bool(spec.get('id_from_code')))
        # Only remember a check of the design actually in use; trying another
        # one out should not mark the live choice as broken.
        if template_id and template_id == (slot.template_id or ''):
            cert_slots.record_check(slot, ok, note)
        return Response({'ok': ok, 'note': note, 'detail': detail, 'slot': _row(slot)})


def _actor(request):
    u = request.user
    return (u.get_full_name() or u.username or u.email or 'superadmin')[:120]
