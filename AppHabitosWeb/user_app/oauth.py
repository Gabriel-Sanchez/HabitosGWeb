import base64
import hashlib
import hmac
import json
import secrets
from datetime import timedelta
from urllib.parse import parse_qsl, quote, urlencode, urlparse, urlunparse

from django.db import transaction
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from user_app.models import OAuthAccessToken, OAuthAuthorizationCode, OAuthClient

ACCESS_TOKEN_TTL_SECONDS = 3600
REFRESH_TOKEN_TTL_DAYS = 30
AUTH_CODE_TTL_MINUTES = 5
SUPPORTED_SCOPES = ['habitos:read', 'habitos:write']


def _origin(request):
    return f"{request.scheme}://{request.get_host()}"


def _cors(response):
    response['Access-Control-Allow-Origin'] = '*'
    response['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
    response['Access-Control-Allow-Headers'] = 'Authorization, Content-Type, Accept'
    return response


def _oauth_error(error, description, status=400):
    resp = JsonResponse({'error': error, 'error_description': description}, status=status)
    resp['Cache-Control'] = 'no-store'
    resp['Pragma'] = 'no-cache'
    return _cors(resp)


def _is_valid_redirect_uri(uri):
    if not isinstance(uri, str) or not uri.strip():
        return False
    parsed = urlparse(uri.strip())
    if parsed.fragment:
        return False
    if parsed.scheme == 'https' and bool(parsed.netloc):
        return True
    if parsed.scheme == 'http' and parsed.hostname in ('localhost', '127.0.0.1', '::1'):
        return True
    return False


def _append_query_params(url, params):
    parsed = urlparse(url)
    existing = dict(parse_qsl(parsed.query, keep_blank_values=True))
    existing.update({k: v for k, v in params.items() if v is not None})
    new_query = urlencode(existing)
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, new_query, parsed.fragment))


def _verify_pkce_s256(code_verifier, code_challenge):
    if not code_verifier or not code_challenge:
        return False
    if not (43 <= len(code_verifier) <= 128):
        return False
    digest = hashlib.sha256(code_verifier.encode('ascii')).digest()
    computed = base64.urlsafe_b64encode(digest).rstrip(b'=').decode('ascii')
    return hmac.compare_digest(computed, code_challenge)


def _extract_token_params(request):
    content_type = (request.content_type or '').lower()
    if 'application/json' in content_type:
        try:
            data = json.loads(request.body or b'{}')
            return data if isinstance(data, dict) else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None
    if request.POST:
        return request.POST.dict()
    if request.body:
        decoded = request.body.decode('utf-8', errors='replace')
        try:
            parsed = json.loads(decoded)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
        return dict(parse_qsl(decoded, keep_blank_values=True))
    return {}


def _extract_basic_credentials(request):
    auth = request.META.get('HTTP_AUTHORIZATION', '')
    if not auth.lower().startswith('basic '):
        return None, None
    encoded = auth.split(' ', 1)[1].strip()
    try:
        decoded = base64.b64decode(encoded).decode('utf-8')
    except Exception:
        return None, None
    if ':' not in decoded:
        return None, None
    return decoded.split(':', 1)


def oauth_protected_resource_metadata(request):
    if request.method == 'OPTIONS':
        return _cors(HttpResponse(status=204))
    if request.method != 'GET':
        return _cors(JsonResponse({'error': 'Method not allowed'}, status=405))
    origin = _origin(request)
    return _cors(
        JsonResponse(
            {
                'resource': f'{origin}/mcp/',
                'authorization_servers': [origin],
                'bearer_methods_supported': ['header'],
                'scopes_supported': SUPPORTED_SCOPES,
            }
        )
    )


def oauth_authorization_server_metadata(request):
    if request.method == 'OPTIONS':
        return _cors(HttpResponse(status=204))
    if request.method != 'GET':
        return _cors(JsonResponse({'error': 'Method not allowed'}, status=405))
    origin = _origin(request)
    return _cors(
        JsonResponse(
            {
                'issuer': origin,
                'authorization_endpoint': f'{origin}/oauth/authorize',
                'token_endpoint': f'{origin}/oauth/token',
                'registration_endpoint': f'{origin}/oauth/register',
                'revocation_endpoint': f'{origin}/oauth/revoke',
                'response_types_supported': ['code'],
                'response_modes_supported': ['query'],
                'grant_types_supported': ['authorization_code', 'refresh_token'],
                'token_endpoint_auth_methods_supported': ['none', 'client_secret_post', 'client_secret_basic'],
                'code_challenge_methods_supported': ['S256'],
                'scopes_supported': SUPPORTED_SCOPES,
            }
        )
    )


@csrf_exempt
def oauth_register_view(request):
    """RFC 7591 Dynamic Client Registration para conectores remotos MCP."""
    if request.method == 'OPTIONS':
        return _cors(HttpResponse(status=204))
    if request.method != 'POST':
        return _oauth_error('invalid_request', 'Se requiere método POST.', status=405)

    try:
        payload = json.loads(request.body or b'{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _oauth_error('invalid_client_metadata', 'JSON inválido.', status=400)

    if not isinstance(payload, dict):
        return _oauth_error('invalid_client_metadata', 'El cuerpo debe ser un objeto JSON.', status=400)

    redirect_uris = payload.get('redirect_uris')
    if not isinstance(redirect_uris, list) or not redirect_uris:
        return _oauth_error('invalid_redirect_uri', "'redirect_uris' debe ser una lista no vacía.", status=400)

    cleaned_uris = []
    for uri in redirect_uris:
        if not _is_valid_redirect_uri(uri):
            return _oauth_error(
                'invalid_redirect_uri',
                f"redirect_uri inválido o inseguro: '{uri}'. Debe usar https:// o http://localhost.",
                status=400,
            )
        cleaned_uris.append(uri.strip())

    auth_method = payload.get('token_endpoint_auth_method', 'none')
    if auth_method not in ('none', 'client_secret_post', 'client_secret_basic'):
        return _oauth_error('invalid_client_metadata', f"Método de autenticación no soportado: '{auth_method}'.", status=400)

    client_name = str(payload.get('client_name') or 'MCP Client').strip()[:150] or 'MCP Client'
    client_secret = '' if auth_method == 'none' else secrets.token_urlsafe(32)

    client = OAuthClient.objects.create(
        client_name=client_name,
        client_secret=client_secret,
        redirect_uris=cleaned_uris,
        token_endpoint_auth_method=auth_method,
    )

    response_data = {
        'client_id': client.client_id,
        'client_name': client.client_name,
        'redirect_uris': client.redirect_uris,
        'token_endpoint_auth_method': client.token_endpoint_auth_method,
        'grant_types': ['authorization_code', 'refresh_token'],
        'response_types': ['code'],
    }
    if client_secret:
        response_data['client_secret'] = client_secret
        response_data['client_secret_expires_at'] = 0

    return _cors(JsonResponse(response_data, status=201))


def oauth_authorize_view(request):
    """Endpoint de autorización OAuth 2.0 + PKCE (pantalla de consentimiento)."""
    params = request.GET if request.method == 'GET' else request.POST
    response_type = params.get('response_type', '')
    client_id = params.get('client_id', '')
    redirect_uri = params.get('redirect_uri', '')
    state = params.get('state', '')
    code_challenge = params.get('code_challenge', '')
    code_challenge_method = params.get('code_challenge_method', '')
    scope = (params.get('scope') or ' '.join(SUPPORTED_SCOPES)).strip()
    resource = (params.get('resource') or '').strip()

    if not client_id:
        return _oauth_error('invalid_request', 'Falta el parámetro client_id.', status=400)

    try:
        client = OAuthClient.objects.get(client_id=client_id)
    except OAuthClient.DoesNotExist:
        return _oauth_error('invalid_client', 'client_id no registrado.', status=400)

    if not redirect_uri or redirect_uri not in client.redirect_uris:
        return _oauth_error('invalid_redirect_uri', 'redirect_uri no coincide con los registrados para este cliente.', status=400)

    if response_type != 'code':
        return HttpResponseRedirect(
            _append_query_params(redirect_uri, {'error': 'unsupported_response_type', 'state': state or None})
        )

    if not code_challenge or code_challenge_method != 'S256':
        return HttpResponseRedirect(
            _append_query_params(
                redirect_uri,
                {
                    'error': 'invalid_request',
                    'error_description': 'PKCE con code_challenge_method=S256 es obligatorio.',
                    'state': state or None,
                },
            )
        )

    if not request.user.is_authenticated:
        next_target = quote(request.get_full_path(), safe='')
        return HttpResponseRedirect(f'/users/login/?next={next_target}')

    if request.method == 'GET':
        return render(
            request,
            'users/oauth_authorize.html',
            {
                'client': client,
                'user': request.user,
                'response_type': response_type,
                'client_id': client_id,
                'redirect_uri': redirect_uri,
                'state': state,
                'code_challenge': code_challenge,
                'code_challenge_method': code_challenge_method,
                'scope': scope,
                'resource': resource,
                'scopes_list': [s for s in scope.split() if s],
            },
        )

    if request.method == 'POST':
        decision = request.POST.get('decision', '')
        if decision != 'approve':
            return HttpResponseRedirect(
                _append_query_params(redirect_uri, {'error': 'access_denied', 'state': state or None})
            )

        auth_code = OAuthAuthorizationCode.objects.create(
            client=client,
            user=request.user,
            redirect_uri=redirect_uri,
            code_challenge=code_challenge,
            code_challenge_method='S256',
            scope=scope[:255],
            resource=resource[:500],
            expires_at=timezone.now() + timedelta(minutes=AUTH_CODE_TTL_MINUTES),
        )
        return HttpResponseRedirect(
            _append_query_params(redirect_uri, {'code': auth_code.code, 'state': state or None})
        )

    return _oauth_error('invalid_request', 'Método no permitido.', status=405)


@csrf_exempt
def oauth_token_view(request):
    """Intercambia authorization_code (+ PKCE) o refresh_token por Access Token."""
    if request.method == 'OPTIONS':
        return _cors(HttpResponse(status=204))
    if request.method != 'POST':
        return _oauth_error('invalid_request', 'Se requiere método POST.', status=405)

    params = _extract_token_params(request)
    if params is None:
        return _oauth_error('invalid_request', 'Cuerpo inválido.', status=400)

    basic_id, basic_secret = _extract_basic_credentials(request)
    client_id = params.get('client_id') or basic_id or ''
    client_secret = params.get('client_secret') or basic_secret or ''
    grant_type = params.get('grant_type', '')

    if not client_id:
        return _oauth_error('invalid_client', 'Falta client_id.', status=401)

    try:
        client = OAuthClient.objects.get(client_id=client_id)
    except OAuthClient.DoesNotExist:
        return _oauth_error('invalid_client', 'Cliente OAuth no encontrado.', status=401)

    if client.token_endpoint_auth_method != 'none':
        if not client_secret or not hmac.compare_digest(client.client_secret, client_secret):
            return _oauth_error('invalid_client', 'client_secret inválido.', status=401)

    now = timezone.now()

    if grant_type == 'authorization_code':
        code_val = params.get('code', '')
        redirect_uri = params.get('redirect_uri', '')
        code_verifier = params.get('code_verifier', '')

        if not code_val or not redirect_uri or not code_verifier:
            return _oauth_error('invalid_request', 'code, redirect_uri y code_verifier son obligatorios.', status=400)

        with transaction.atomic():
            try:
                auth_code = OAuthAuthorizationCode.objects.select_related('user').get(
                    code=code_val, client=client
                )
            except OAuthAuthorizationCode.DoesNotExist:
                return _oauth_error('invalid_grant', 'Código de autorización inválido.', status=400)

            if auth_code.used or auth_code.expires_at <= now:
                return _oauth_error('invalid_grant', 'El código de autorización ya fue usado o expiró.', status=400)

            if auth_code.redirect_uri != redirect_uri:
                return _oauth_error('invalid_grant', 'redirect_uri no coincide.', status=400)

            if not _verify_pkce_s256(code_verifier, auth_code.code_challenge):
                return _oauth_error('invalid_grant', 'Verificación PKCE fallida.', status=400)

            updated = OAuthAuthorizationCode.objects.filter(pk=auth_code.pk, used=False).update(used=True)
            if updated == 0:
                return _oauth_error('invalid_grant', 'El código ya fue utilizado.', status=400)

            token_obj = OAuthAccessToken.objects.create(
                client=client,
                user=auth_code.user,
                scope=auth_code.scope,
                expires_at=now + timedelta(seconds=ACCESS_TOKEN_TTL_SECONDS),
                refresh_expires_at=now + timedelta(days=REFRESH_TOKEN_TTL_DAYS),
            )

        resp = JsonResponse(
            {
                'access_token': token_obj.access_token,
                'token_type': 'Bearer',
                'expires_in': ACCESS_TOKEN_TTL_SECONDS,
                'refresh_token': token_obj.refresh_token,
                'scope': token_obj.scope,
            }
        )
        resp['Cache-Control'] = 'no-store'
        resp['Pragma'] = 'no-cache'
        return _cors(resp)

    if grant_type == 'refresh_token':
        refresh_val = params.get('refresh_token', '')
        if not refresh_val:
            return _oauth_error('invalid_request', 'Falta refresh_token.', status=400)

        with transaction.atomic():
            try:
                old_token = OAuthAccessToken.objects.select_related('user').get(
                    refresh_token=refresh_val, client=client, is_active=True
                )
            except OAuthAccessToken.DoesNotExist:
                return _oauth_error('invalid_grant', 'refresh_token inválido o revocado.', status=400)

            if old_token.refresh_expires_at <= now or not old_token.user.is_active:
                return _oauth_error('invalid_grant', 'refresh_token expirado.', status=400)

            OAuthAccessToken.objects.filter(pk=old_token.pk).update(is_active=False)
            new_token = OAuthAccessToken.objects.create(
                client=client,
                user=old_token.user,
                scope=old_token.scope,
                expires_at=now + timedelta(seconds=ACCESS_TOKEN_TTL_SECONDS),
                refresh_expires_at=now + timedelta(days=REFRESH_TOKEN_TTL_DAYS),
            )

        resp = JsonResponse(
            {
                'access_token': new_token.access_token,
                'token_type': 'Bearer',
                'expires_in': ACCESS_TOKEN_TTL_SECONDS,
                'refresh_token': new_token.refresh_token,
                'scope': new_token.scope,
            }
        )
        resp['Cache-Control'] = 'no-store'
        resp['Pragma'] = 'no-cache'
        return _cors(resp)

    return _oauth_error('unsupported_grant_type', f"grant_type no soportado: '{grant_type}'.", status=400)


@csrf_exempt
def oauth_revoke_view(request):
    """RFC 7009 revocación de access_token o refresh_token."""
    if request.method == 'OPTIONS':
        return _cors(HttpResponse(status=204))
    if request.method != 'POST':
        return _oauth_error('invalid_request', 'Se requiere método POST.', status=405)

    params = _extract_token_params(request) or {}
    token_val = params.get('token', '')
    if token_val:
        OAuthAccessToken.objects.filter(access_token=token_val).update(is_active=False)
        OAuthAccessToken.objects.filter(refresh_token=token_val).update(is_active=False)
    return _cors(JsonResponse({'status': 'revoked'}))
