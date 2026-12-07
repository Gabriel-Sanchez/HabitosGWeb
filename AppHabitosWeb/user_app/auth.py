from datetime import timedelta
from functools import wraps

from django.http import JsonResponse
from django.utils import timezone

from user_app.models import ApiToken, OAuthAccessToken


def _extract_bearer_token(request):
    auth_header = request.META.get('HTTP_AUTHORIZATION', '')
    if not auth_header:
        return None
    parts = auth_header.split(' ', 1)
    if len(parts) != 2 or parts[0].lower() != 'bearer':
        return None
    return parts[1].strip() or None


class BearerCsrfExemptMiddleware:
    """
    Valida tokens Bearer (ApiToken estático o OAuthAccessToken) antes de
    CsrfViewMiddleware para eximir de CSRF las peticiones autenticadas por Bearer.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        key = _extract_bearer_token(request)
        if key:
            token = (
                ApiToken.objects.select_related('user')
                .filter(key=key, is_active=True, user__is_active=True)
                .first()
            )
            if token is not None:
                request._bearer_token = token
                request._dont_enforce_csrf_checks = True
            else:
                oauth_token = (
                    OAuthAccessToken.objects.select_related('user')
                    .filter(
                        access_token=key,
                        is_active=True,
                        expires_at__gt=timezone.now(),
                        user__is_active=True,
                    )
                    .first()
                )
                if oauth_token is not None:
                    request._oauth_token = oauth_token
                    request._dont_enforce_csrf_checks = True
                else:
                    request._invalid_bearer_token = True
        return self.get_response(request)


class BearerUserMiddleware:
    """
    Asigna request.user cuando la petición trae un ApiToken u OAuthAccessToken válido,
    después de que AuthenticationMiddleware haya procesado la sesión estándar.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        now = timezone.now()
        token = getattr(request, '_bearer_token', None)
        if token is not None:
            request.user = token.user
            request.api_token = token
            if token.last_used_at is None or (now - token.last_used_at) > timedelta(minutes=5):
                ApiToken.objects.filter(pk=token.pk).update(last_used_at=now)
        else:
            oauth_token = getattr(request, '_oauth_token', None)
            if oauth_token is not None:
                request.user = oauth_token.user
                request.oauth_token = oauth_token
                if oauth_token.last_used_at is None or (now - oauth_token.last_used_at) > timedelta(minutes=5):
                    OAuthAccessToken.objects.filter(pk=oauth_token.pk).update(last_used_at=now)
        return self.get_response(request)


def api_login_required(view_func):
    """Decorador para endpoints JSON: retorna 401 en lugar de redirigir al login HTML."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if getattr(request, '_invalid_bearer_token', False):
            return JsonResponse({'error': 'Token de API inválido, expirado o revocado'}, status=401)
        if not getattr(request, 'user', None) or not request.user.is_authenticated:
            return JsonResponse({'error': 'Usuario no autenticado'}, status=401)
        return view_func(request, *args, **kwargs)

    return _wrapped
