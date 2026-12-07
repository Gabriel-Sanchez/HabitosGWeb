from django.contrib import admin

from user_app.models import ApiToken, OAuthAccessToken, OAuthAuthorizationCode, OAuthClient, Profile


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'inicio_dia', 'fin_dia')


@admin.register(ApiToken)
class ApiTokenAdmin(admin.ModelAdmin):
    list_display = ('user', 'name', 'is_active', 'created_at', 'last_used_at')
    list_filter = ('is_active',)
    search_fields = ('user__username', 'name')
    readonly_fields = ('key', 'created_at', 'last_used_at')


@admin.register(OAuthClient)
class OAuthClientAdmin(admin.ModelAdmin):
    list_display = ('client_name', 'client_id', 'token_endpoint_auth_method', 'created_at')
    search_fields = ('client_name', 'client_id')


@admin.register(OAuthAuthorizationCode)
class OAuthAuthorizationCodeAdmin(admin.ModelAdmin):
    list_display = ('user', 'client', 'used', 'expires_at', 'created_at')
    list_filter = ('used',)


@admin.register(OAuthAccessToken)
class OAuthAccessTokenAdmin(admin.ModelAdmin):
    list_display = ('user', 'client', 'is_active', 'expires_at', 'last_used_at')
    list_filter = ('is_active',)
    search_fields = ('user__username', 'client__client_name')

