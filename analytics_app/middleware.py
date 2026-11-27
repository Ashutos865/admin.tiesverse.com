from django.conf import settings
from django.http import HttpResponse
from django.utils.cache import patch_vary_headers


class AnalyticsCorsMiddleware:
    """Collector-specific CORS and Origin gate, before the project's broad CORS layer."""

    SITE_ORIGINS = {'https://tiesverse.com', 'https://www.tiesverse.com'}
    DEV_ORIGINS = {
        'http://localhost:3000', 'http://localhost:5173', 'http://localhost:5174',
        'http://127.0.0.1:3000', 'http://127.0.0.1:5173', 'http://127.0.0.1:5174',
    }
    EVENTS = '/api/visitor-analytics/events/'
    SUMMARY = '/api/visitor-analytics/summary/'
    PEOPLE = '/api/visitor-analytics/people/'

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path not in (self.EVENTS, self.SUMMARY, self.PEOPLE):
            return self.get_response(request)
        origin = request.headers.get('Origin', '')
        allowed = self.SITE_ORIGINS | (self.DEV_ORIGINS if settings.DEBUG else set())
        if request.path == self.EVENTS:
            if origin not in allowed or request.method not in ('POST', 'OPTIONS'):
                return HttpResponse(status=403 if origin not in allowed else 405)
            if request.method == 'OPTIONS':
                if (request.headers.get('Access-Control-Request-Method') != 'POST'
                        or any(h.strip().lower() != 'content-type' for h in
                               request.headers.get('Access-Control-Request-Headers', '').split(',') if h.strip())):
                    return HttpResponse(status=403)
                response = HttpResponse(status=204)
            else:
                response = self.get_response(request)
            response['Access-Control-Allow-Origin'] = origin
            if 'Access-Control-Allow-Credentials' in response:
                del response['Access-Control-Allow-Credentials']
            response['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
            response['Access-Control-Allow-Headers'] = 'Content-Type'
            response['Access-Control-Max-Age'] = '600'
        else:
            # HQ and the Admin API are separate origins. Permit only HQ's
            # authenticated read requests; the view still checks superuser access.
            if origin and origin != 'https://hq.tiesverse.com' and not (
                    settings.DEBUG and origin in self.DEV_ORIGINS):
                return HttpResponse(status=403)
            if request.method == 'OPTIONS':
                requested_headers = [h.strip().lower() for h in
                                     request.headers.get('Access-Control-Request-Headers', '').split(',') if h.strip()]
                if (not origin or request.headers.get('Access-Control-Request-Method') != 'GET'
                        or any(h not in ('authorization', 'content-type') for h in requested_headers)):
                    return HttpResponse(status=403)
                response = HttpResponse(status=204)
            elif request.method == 'GET':
                response = self.get_response(request)
            else:
                return HttpResponse(status=405)
            if origin:
                response['Access-Control-Allow-Origin'] = origin
            elif 'Access-Control-Allow-Origin' in response:
                del response['Access-Control-Allow-Origin']
            if 'Access-Control-Allow-Credentials' in response:
                del response['Access-Control-Allow-Credentials']
            response['Access-Control-Allow-Methods'] = 'GET, OPTIONS'
            response['Access-Control-Allow-Headers'] = 'Authorization, Content-Type'
            response['Access-Control-Max-Age'] = '600'
        patch_vary_headers(response, ('Origin',))
        response['Cache-Control'] = 'private, no-store'
        return response
