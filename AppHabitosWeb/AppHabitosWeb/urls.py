"""AppHabitosWeb URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/3.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

from habitos_app.mcp_server import mcp_endpoint
from user_app import oauth as user_oauth

urlpatterns = [
    path('admin/', admin.site.urls),
    path('home/', include('base_app.urls')),
    path('habitos/', include('habitos_app.urls')),
    path('pomodoro/', include('pomodoro_app.urls')),
    path('users/', include('user_app.urls')),
    path('api/v1/', include('habitos_app.api_v1_urls')),
    path('mcp/', mcp_endpoint, name='mcp_endpoint'),
    path('mcp', mcp_endpoint, name='mcp_endpoint_noslash'),
    path('.well-known/oauth-protected-resource', user_oauth.oauth_protected_resource_metadata, name='oauth_protected_resource'),
    path('.well-known/oauth-protected-resource/mcp', user_oauth.oauth_protected_resource_metadata, name='oauth_protected_resource_mcp'),
    path('.well-known/oauth-authorization-server', user_oauth.oauth_authorization_server_metadata, name='oauth_authorization_server'),
    path('.well-known/openid-configuration', user_oauth.oauth_authorization_server_metadata, name='oauth_openid_config'),
    path('oauth/register', user_oauth.oauth_register_view, name='oauth_register'),
    path('oauth/authorize', user_oauth.oauth_authorize_view, name='oauth_authorize'),
    path('oauth/token', user_oauth.oauth_token_view, name='oauth_token'),
    path('oauth/revoke', user_oauth.oauth_revoke_view, name='oauth_revoke'),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)