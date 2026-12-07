import secrets
from django.db import models
from django.contrib.auth.models import User


def generate_api_token_key():
    """Genera un token seguro para autenticación Bearer en API v1 y MCP."""
    return secrets.token_urlsafe(32)


def generate_oauth_client_id():
    return f"habitos_{secrets.token_urlsafe(18)}"


def generate_oauth_code():
    return secrets.token_urlsafe(48)


def generate_oauth_token():
    return secrets.token_urlsafe(48)


class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    picture = models.ImageField(
        upload_to = "userimage",
        blank= True, null= True
    )
    inicio_dia = models.TimeField(
        default='00:00',
        help_text="Hora de inicio del día para cálculos de tiempo"
    )
    fin_dia = models.TimeField(
        default='23:59',
        help_text="Hora de fin del día para cálculos de tiempo restante"
    )
    
    def __str__(self):
        return self.user.username


class ApiToken(models.Model):
    """Token Bearer personal para integraciones externas (MCP, Claude, ChatGPT)."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='api_tokens')
    name = models.CharField(max_length=100, default='MCP Token')
    key = models.CharField(max_length=64, unique=True, db_index=True, default=generate_api_token_key)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.user.username} - {self.name}"


class OAuthClient(models.Model):
    """Cliente OAuth 2.0 registrado dinámicamente (ChatGPT, Claude.ai, etc.)."""
    client_id = models.CharField(max_length=80, unique=True, db_index=True, default=generate_oauth_client_id)
    client_secret = models.CharField(max_length=128, blank=True, default='')
    client_name = models.CharField(max_length=150, default='MCP Client')
    redirect_uris = models.JSONField(default=list)
    token_endpoint_auth_method = models.CharField(max_length=32, default='none')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.client_name} ({self.client_id})"


class OAuthAuthorizationCode(models.Model):
    """Código temporal de autorización OAuth 2.0 + PKCE (un solo uso)."""
    code = models.CharField(max_length=128, unique=True, db_index=True, default=generate_oauth_code)
    client = models.ForeignKey(OAuthClient, on_delete=models.CASCADE, related_name='auth_codes')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='oauth_codes')
    redirect_uri = models.URLField(max_length=500)
    code_challenge = models.CharField(max_length=128)
    code_challenge_method = models.CharField(max_length=10, default='S256')
    scope = models.CharField(max_length=255, default='habitos:read habitos:write')
    resource = models.CharField(max_length=500, blank=True, default='')
    expires_at = models.DateTimeField()
    used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Code({self.user.username} -> {self.client.client_name})"


class OAuthAccessToken(models.Model):
    """Access/Refresh Token OAuth 2.0 emitido para un usuario y cliente MCP."""
    access_token = models.CharField(max_length=128, unique=True, db_index=True, default=generate_oauth_token)
    refresh_token = models.CharField(max_length=128, unique=True, db_index=True, default=generate_oauth_token)
    client = models.ForeignKey(OAuthClient, on_delete=models.CASCADE, related_name='access_tokens')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='oauth_tokens')
    scope = models.CharField(max_length=255, default='habitos:read habitos:write')
    expires_at = models.DateTimeField()
    refresh_expires_at = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"OAuthToken({self.user.username} -> {self.client.client_name})"


