from django.conf import settings
from django.contrib.auth.views import redirect_to_login


class PrivateDeploymentMiddleware:
    """Require authentication for all operational pages when MEDRELAY_PRIVATE_DEPLOYMENT=True."""

    EXEMPT_PREFIXES = ('/health/', '/admin/', '/static/')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if getattr(settings, 'MEDRELAY_PRIVATE_DEPLOYMENT', False):
            path = request.path_info or '/'
            login_url = settings.LOGIN_URL
            is_exempt = path == login_url or any(path.startswith(p) for p in self.EXEMPT_PREFIXES)
            if not is_exempt and not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path(), login_url)

        return self.get_response(request)
