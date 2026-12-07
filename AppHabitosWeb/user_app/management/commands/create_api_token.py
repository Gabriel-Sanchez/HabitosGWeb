from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from user_app.models import ApiToken


class Command(BaseCommand):
    help = 'Crea o lista tokens Bearer para acceder a la API REST v1 y al servidor MCP.'

    def add_arguments(self, parser):
        parser.add_argument('username', type=str, help='Nombre de usuario dueño del token')
        parser.add_argument('--name', type=str, default='MCP Token', help='Etiqueta descriptiva del token')
        parser.add_argument('--list', action='store_true', help='Listar tokens activos del usuario en lugar de crear uno')

    def handle(self, *args, **options):
        username = options['username']
        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist as exc:
            raise CommandError(f"Usuario '{username}' no encontrado.") from exc

        if options['list']:
            tokens = ApiToken.objects.filter(user=user).order_by('-created_at')
            if not tokens.exists():
                self.stdout.write(self.style.WARNING(f"El usuario '{username}' no tiene tokens."))
                return
            for token in tokens:
                status = 'activo' if token.is_active else 'revocado'
                prefix = token.key[:8]
                self.stdout.write(f"[{token.id}] {token.name} ({status}) - {prefix}... - creado: {token.created_at}")
            return

        token = ApiToken.objects.create(user=user, name=options['name'])
        self.stdout.write(self.style.SUCCESS(f"Token creado para '{username}' ({token.name}):"))
        self.stdout.write(token.key)
