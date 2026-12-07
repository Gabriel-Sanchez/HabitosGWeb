import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone as dt_timezone
from io import StringIO
from urllib.parse import parse_qs, urlparse

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from habitos_app.models import Baul, Habito, Historial_habitos, Subtarea, Tag, TagStats, TiposHabitos
from user_app.models import ApiToken


class HabitosApiAndMcpTests(TestCase):
    def setUp(self):
        self.tipo_pomo = TiposHabitos.objects.create(numero=1, nombre='Pomodoro')
        self.tipo_checker = TiposHabitos.objects.create(numero=2, nombre='Checker')
        self.tipo_sw = TiposHabitos.objects.create(numero=3, nombre='StopWatch')

        self.user1 = User.objects.create_user(username='alice', password='secret123', first_name='Alice')
        self.user2 = User.objects.create_user(username='bob', password='secret123', first_name='Bob')

        self.token1 = ApiToken.objects.create(user=self.user1, name='Alice MCP')
        self.token2 = ApiToken.objects.create(user=self.user2, name='Bob MCP')

        self.client_u1 = Client()
        self.client_u1.force_login(self.user1)

        self.client_u2 = Client()
        self.client_u2.force_login(self.user2)

        self.anon = Client()

    def _bearer_headers(self, token_key):
        return {'HTTP_AUTHORIZATION': f'Bearer {token_key}'}

    def test_unauthenticated_requests_return_401(self):
        for url in (
            '/habitos/getHabitosR/',
            '/habitos/get_listHabitos_Sort/',
            '/habitos/tags/',
            '/habitos/baules/',
            '/api/v1/today/',
            '/api/v1/habitos/',
            '/api/v1/historial/',
            '/mcp/',
        ):
            resp = self.anon.get(url)
            self.assertEqual(resp.status_code, 401, f'Expected 401 on {url}, got {resp.status_code}')

    def test_idor_protection_across_legacy_and_v1(self):
        hab_u1 = Habito.objects.create(
            numero=1,
            nombre='Leer',
            work_time=25,
            short_break=5,
            count=1,
            type=self.tipo_pomo,
            orden_n=1,
            fk_user=self.user1,
        )
        # User 2 cannot read, edit, complete, archive or delete User 1's habit
        self.assertEqual(self.client_u2.get(f'/habitos/getHistorialHabito/{hab_u1.id}').status_code, 404)
        self.assertEqual(
            self.client_u2.post(
                '/habitos/delete_habito/',
                data=json.dumps({'id': hab_u1.id}),
                content_type='application/json',
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client_u2.post(
                '/pomodoro/set_Inicio_Habito/',
                data=json.dumps({'id_habito': hab_u1.id}),
                content_type='application/json',
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client_u2.get(f'/api/v1/habitos/{hab_u1.id}/').status_code,
            404,
        )
        self.assertEqual(
            self.client_u2.patch(
                f'/api/v1/habitos/{hab_u1.id}/',
                data=json.dumps({'nombre': 'Hackeado'}),
                content_type='application/json',
            ).status_code,
            404,
        )
        hab_u1.refresh_from_db()
        self.assertEqual(hab_u1.nombre, 'Leer')

    def test_token_auth_exchange_manage_and_cli_command(self):
        # Exchange credentials for token
        resp = self.anon.post(
            '/users/api/auth/token/',
            data=json.dumps({'username': 'alice', 'password': 'secret123', 'name': 'Claude Desktop'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        new_token = data['token']
        token_id = data['token_id']

        # Use Bearer token on protected endpoint
        today_resp = self.anon.get('/api/v1/today/', **self._bearer_headers(new_token))
        self.assertEqual(today_resp.status_code, 200)

        # List tokens
        list_resp = self.anon.get('/users/api/tokens/', **self._bearer_headers(new_token))
        self.assertEqual(list_resp.status_code, 200)
        self.assertGreaterEqual(len(list_resp.json()['tokens']), 2)

        # Revoke token
        del_resp = self.anon.delete(f'/users/api/tokens/{token_id}/', **self._bearer_headers(new_token))
        self.assertEqual(del_resp.status_code, 200)

        # Revoked token is rejected
        rejected = self.anon.get('/api/v1/today/', **self._bearer_headers(new_token))
        self.assertEqual(rejected.status_code, 401)

        # CLI management command
        out = StringIO()
        call_command('create_api_token', 'alice', '--name', 'CLI Test', stdout=out)
        self.assertIn('Token creado para', out.getvalue())

    def test_timezone_bug_fixed_in_obtenerHistorialFormateado(self):
        hab = Habito.objects.create(
            numero=10,
            nombre='Meditar',
            work_time=15,
            short_break=0,
            count=1,
            type=self.tipo_pomo,
            orden_n=1,
            fk_user=self.user1,
        )
        # 2026-12-07 02:30 UTC is 2026-12-06 21:30 in America/Panama (UTC-5)
        utc_dt = datetime(2026, 12, 7, 2, 30, tzinfo=dt_timezone.utc)
        hist = Historial_habitos.objects.create(
            fk_habito=hab,
            fecha_inicio=utc_dt,
            fecha_fin=utc_dt + timedelta(minutes=15),
            duracion=timedelta(minutes=15),
            duracion_descanso=timedelta(0),
        )
        formateado = hist.obtenerHistorialFormateado()
        self.assertEqual(formateado['fecha'], '2026-12-06')
        self.assertEqual(formateado['fecha_inicio'].isoformat(), '2026-12-06')

    def test_tag_uniqueness_is_per_user(self):
        r1 = self.client_u1.post(
            '/api/v1/tags/',
            data=json.dumps({'nombre': 'Salud', 'color': '#10B981'}),
            content_type='application/json',
        )
        self.assertEqual(r1.status_code, 201)

        # User 2 can also create a tag named 'Salud'
        r2 = self.client_u2.post(
            '/api/v1/tags/',
            data=json.dumps({'nombre': 'Salud', 'color': '#3B82F6'}),
            content_type='application/json',
        )
        self.assertEqual(r2.status_code, 201)

        # Duplicate for same user fails with 409
        r_dup = self.client_u1.post(
            '/api/v1/tags/',
            data=json.dumps({'nombre': 'Salud', 'color': '#000000'}),
            content_type='application/json',
        )
        self.assertEqual(r_dup.status_code, 409)

    def test_legacy_android_flow_and_query_optimization(self):
        # Create tag & 15 habits with history to verify no N+1 query explosion
        tag = Tag.objects.create(nombre='Estudio', color='#FF0000', fk_user=self.user1)
        now = timezone.now()
        for i in range(15):
            h = Habito.objects.create(
                numero=100 + i,
                nombre=f'Habito {i}',
                work_time=20,
                short_break=5,
                count=1,
                type=self.tipo_pomo,
                orden_n=i,
                fk_user=self.user1,
            )
            h.tags.add(tag)
            Subtarea.objects.create(fk_habito=h, nombre=f'Sub {i}')
            Historial_habitos.objects.create(
                fk_habito=h,
                fecha_inicio=now - timedelta(days=1),
                fecha_fin=now - timedelta(days=1) + timedelta(minutes=20),
                duracion=timedelta(minutes=20),
                duracion_descanso=timedelta(0),
            )

        with CaptureQueriesContext(connection) as ctx:
            resp = self.client_u1.get('/habitos/getHabitosR/')
        self.assertEqual(resp.status_code, 200)
        # Should be ~6 queries total instead of >60 (no per-habit N+1)
        self.assertLessEqual(len(ctx), 12, f'Expected <=12 queries, got {len(ctx)}')

        # Create via legacy guardar_habito
        save_resp = self.client_u1.post(
            '/habitos/guardar_habito/',
            data=json.dumps({
                'nombre': 'Correr',
                'comentarios': '5km',
                'work_time': 30,
                'short_break': 5,
                'count': 1,
                'type': 1,
                'orden_n': 99,
                'color': '#00FF00',
                'archivado': 0,
                'objetivo': 30,
                'tags': [tag.id],
                'subtareas': [{'nombre': 'Calentar'}],
            }),
            content_type='application/json',
        )
        self.assertEqual(save_resp.status_code, 200)
        save_data = save_resp.json()
        self.assertEqual(save_data['status'], 'success')
        correr_id = save_data['id']

        # Complete via legacy setHistory
        hist_resp = self.client_u1.post(
            f'/habitos/setHistory/{correr_id}',
            data=json.dumps({
                'fechaInicio': (now - timedelta(minutes=30)).isoformat(),
                'fechaFin': now.isoformat(),
                'duracionDescanso': 5,
            }),
            content_type='application/json',
        )
        self.assertEqual(hist_resp.status_code, 200)

        # Verify TagStats updated
        today_local = timezone.localtime(now).date()
        tag_stat = TagStats.objects.get(tag=tag, fecha=today_local)
        self.assertAlmostEqual(tag_stat.tiempo_en_minutos(), 30.0, places=1)

        # Edit duration via legacy endpoint and verify TagStats delta
        edit_dur_resp = self.client_u1.post(
            f'/habitos/editarDuracionForm_Habito/{correr_id}',
            data=json.dumps({
                'fecha': today_local.strftime('%Y-%m-%d'),
                'horas': 0,
                'minutos': 45,
                'segundos': 0,
            }),
            content_type='application/json',
        )
        self.assertEqual(edit_dur_resp.status_code, 200)
        tag_stat.refresh_from_db()
        self.assertAlmostEqual(tag_stat.tiempo_en_minutos(), 45.0, places=1)

        # Pomodoro endpoints
        pomo_start = self.client_u1.post(
            '/pomodoro/set_Inicio_Habito/',
            data=json.dumps({'id_habito': correr_id}),
            content_type='application/json',
        )
        self.assertEqual(pomo_start.status_code, 200)

    def test_api_v1_crud_history_stats_and_openapi(self):
        headers = self._bearer_headers(self.token1.key)

        # Create tag & baul
        tag_resp = self.anon.post(
            '/api/v1/tags/',
            data=json.dumps({'nombre': 'Trabajo', 'color': '#2563EB'}),
            content_type='application/json',
            **headers,
        )
        self.assertEqual(tag_resp.status_code, 201)
        tag_id = tag_resp.json()['tag']['id']

        # Create habit via v1
        create_resp = self.anon.post(
            '/api/v1/habitos/',
            data=json.dumps({
                'nombre': 'Deep Work',
                'type': 1,
                'work_time': 50,
                'short_break': 10,
                'count': 2,
                'tags': [tag_id],
                'subtareas': [{'nombre': 'Cerrar correo'}],
                'es_favorito': True,
            }),
            content_type='application/json',
            **headers,
        )
        self.assertEqual(create_resp.status_code, 201)
        hab_id = create_resp.json()['habito']['id']
        sub_id = create_resp.json()['habito']['subtareas'][0]['id']

        # Toggle subtask
        tog = self.anon.post(f'/api/v1/subtareas/{sub_id}/toggle/', **headers)
        self.assertEqual(tog.status_code, 200)
        self.assertTrue(tog.json()['completada'])

        # Patch habit
        patch_resp = self.anon.patch(
            f'/api/v1/habitos/{hab_id}/',
            data=json.dumps({'work_time': 45, 'comentarios': 'Bloques de 45m'}),
            content_type='application/json',
            **headers,
        )
        self.assertEqual(patch_resp.status_code, 200)
        self.assertEqual(patch_resp.json()['habito']['work_time'], 45)

        # Complete habit
        comp_resp = self.anon.post(
            f'/api/v1/habitos/{hab_id}/complete/',
            data=json.dumps({'duracion_minutos': 45}),
            content_type='application/json',
            **headers,
        )
        self.assertEqual(comp_resp.status_code, 201)
        hist_id = comp_resp.json()['historial']['id']

        # Global history filtered by tag
        ghist = self.anon.get(f'/api/v1/historial/?tag_id={tag_id}', **headers)
        self.assertEqual(ghist.status_code, 200)
        self.assertEqual(ghist.json()['total_registros'], 1)

        # Stats endpoint computes real regularity (no hardcoded [40, 35, 20, 5])
        stats = self.anon.get('/api/v1/stats/?periodo=30', **headers)
        self.assertEqual(stats.status_code, 200)
        stats_data = stats.json()
        self.assertTrue(stats_data['success'])
        self.assertEqual(sum(stats_data['regularidad']['data']), 1)

        # Update user config
        cfg = self.anon.patch(
            '/api/v1/user/config/',
            data=json.dumps({'inicio_dia': '07:00', 'fin_dia': '22:30'}),
            content_type='application/json',
            **headers,
        )
        self.assertEqual(cfg.status_code, 200)
        self.assertEqual(cfg.json()['inicio_dia'], '07:00')

        # Delete history entry
        del_hist = self.anon.delete(f'/api/v1/historial/{hist_id}/', **headers)
        self.assertEqual(del_hist.status_code, 200)

        # OpenAPI schema
        openapi_resp = self.anon.get('/api/v1/openapi.json')
        self.assertEqual(openapi_resp.status_code, 200)
        self.assertIn('/api/v1/today/', openapi_resp.json()['paths'])

    def test_mcp_protocol_end_to_end(self):
        headers = self._bearer_headers(self.token1.key)

        def rpc(method, params=None, rpc_id=1):
            payload = {'jsonrpc': '2.0', 'id': rpc_id, 'method': method}
            if params is not None:
                payload['params'] = params
            return self.anon.post('/mcp/', data=json.dumps(payload), content_type='application/json', **headers)

        # initialize
        init_resp = rpc('initialize', {'protocolVersion': '2025-03-26'}, rpc_id=1)
        self.assertEqual(init_resp.status_code, 200)
        self.assertEqual(init_resp.json()['result']['serverInfo']['name'], 'habitos-mcp')

        # notifications/initialized
        notif_resp = self.anon.post(
            '/mcp/',
            data=json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}),
            content_type='application/json',
            **headers,
        )
        self.assertEqual(notif_resp.status_code, 202)

        # tools/list
        tools_resp = rpc('tools/list', rpc_id=2)
        self.assertEqual(tools_resp.status_code, 200)
        tool_names = {t['name'] for t in tools_resp.json()['result']['tools']}
        self.assertIn('create_habit', tool_names)
        self.assertIn('get_habit_history', tool_names)
        self.assertIn('get_global_history', tool_names)
        self.assertIn('update_habit', tool_names)

        # tools/call: create_habit
        create_call = rpc(
            'tools/call',
            {
                'name': 'create_habit',
                'arguments': {
                    'nombre': 'Lectura MCP',
                    'type': 1,
                    'work_time': 25,
                    'short_break': 5,
                    'count': 1,
                    'dias_seleccionados': '1,2,3,4,5',
                },
            },
            rpc_id=3,
        )
        self.assertEqual(create_call.status_code, 200)
        create_res = create_call.json()['result']
        self.assertFalse(create_res['isError'])
        created_hab = json.loads(create_res['content'][0]['text'])['habito']
        hab_id = created_hab['id']

        # tools/call: log_habit_completion
        comp_call = rpc(
            'tools/call',
            {'name': 'log_habit_completion', 'arguments': {'habito_id': hab_id, 'duracion_minutos': 25}},
            rpc_id=4,
        )
        self.assertFalse(comp_call.json()['result']['isError'])

        # tools/call: get_habit_history
        hist_call = rpc(
            'tools/call',
            {'name': 'get_habit_history', 'arguments': {'habito_id': hab_id}},
            rpc_id=5,
        )
        hist_data = json.loads(hist_call.json()['result']['content'][0]['text'])
        self.assertEqual(hist_data['total_registros'], 1)

        # tools/call: update_habit
        upd_call = rpc(
            'tools/call',
            {'name': 'update_habit', 'arguments': {'habito_id': hab_id, 'work_time': 35, 'es_favorito': True}},
            rpc_id=6,
        )
        upd_data = json.loads(upd_call.json()['result']['content'][0]['text'])
        self.assertEqual(upd_data['habito']['work_time'], 35)
        self.assertTrue(upd_data['habito']['es_favorito'])

        # resources/list & resources/read
        res_list = rpc('resources/list', rpc_id=7)
        uris = {r['uri'] for r in res_list.json()['result']['resources']}
        self.assertIn('habitos://today', uris)

        res_read = rpc('resources/read', {'uri': 'habitos://habits'}, rpc_id=8)
        habits_payload = json.loads(res_read.json()['result']['contents'][0]['text'])
        self.assertEqual(len(habits_payload['habitos']), 1)

        # prompts/list & prompts/get
        prompts_list = rpc('prompts/list', rpc_id=9)
        self.assertGreaterEqual(len(prompts_list.json()['result']['prompts']), 3)
        prompt_get = rpc('prompts/get', {'name': 'daily_review'}, rpc_id=10)
        self.assertIn('messages', prompt_get.json()['result'])

    def test_oauth_pkce_discovery_registration_consent_and_mcp_isolation(self):
        # 1. 401 from /mcp/ includes RFC 9728 resource_metadata in WWW-Authenticate
        unauth = self.anon.post(
            '/mcp/',
            data=json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}),
            content_type='application/json',
        )
        self.assertEqual(unauth.status_code, 401)
        www_auth = unauth.headers.get('WWW-Authenticate', '')
        self.assertIn('resource_metadata=', www_auth)
        self.assertIn('/.well-known/oauth-protected-resource', www_auth)

        # 2. Protected Resource & Authorization Server Metadata discovery
        prm = self.anon.get('/.well-known/oauth-protected-resource')
        self.assertEqual(prm.status_code, 200)
        self.assertEqual(prm.json()['bearer_methods_supported'], ['header'])

        asm = self.anon.get('/.well-known/oauth-authorization-server')
        self.assertEqual(asm.status_code, 200)
        meta = asm.json()
        self.assertEqual(meta['code_challenge_methods_supported'], ['S256'])
        self.assertTrue(meta['authorization_endpoint'].endswith('/oauth/authorize'))
        self.assertTrue(meta['token_endpoint'].endswith('/oauth/token'))
        self.assertTrue(meta['registration_endpoint'].endswith('/oauth/register'))

        # 3. Dynamic Client Registration rejects insecure http non-localhost redirect_uri
        bad_reg = self.anon.post(
            '/oauth/register',
            data=json.dumps({'client_name': 'Bad', 'redirect_uris': ['http://evil.example.com/cb']}),
            content_type='application/json',
        )
        self.assertEqual(bad_reg.status_code, 400)

        # Valid registration (public PKCE client like ChatGPT / Claude.ai)
        reg = self.anon.post(
            '/oauth/register',
            data=json.dumps({
                'client_name': 'Claude.ai',
                'redirect_uris': ['https://claude.ai/api/mcp/auth_callback'],
                'token_endpoint_auth_method': 'none',
            }),
            content_type='application/json',
        )
        self.assertEqual(reg.status_code, 201)
        client_id = reg.json()['client_id']

        # 4. PKCE pair
        code_verifier = 'verifier_abcdefghijklmnopqrstuvwxyz_0123456789_ABCD'
        digest = hashlib.sha256(code_verifier.encode('ascii')).digest()
        code_challenge = base64.urlsafe_b64encode(digest).rstrip(b'=').decode('ascii')
        redirect_uri = 'https://claude.ai/api/mcp/auth_callback'

        auth_query = (
            f'/oauth/authorize?response_type=code&client_id={client_id}'
            f'&redirect_uri={redirect_uri}&state=xyz123'
            f'&code_challenge={code_challenge}&code_challenge_method=S256'
        )

        # Unauthenticated redirects to login with ?next=...
        anon_auth = self.anon.get(auth_query)
        self.assertEqual(anon_auth.status_code, 302)
        self.assertIn('/users/login/?next=', anon_auth.headers['Location'])

        # Login via HTML form redirects back to /oauth/authorize
        login_resp = self.anon.post(
            '/users/login/',
            data={'username': 'alice', 'password': 'secret123', 'next': auth_query},
        )
        self.assertEqual(login_resp.status_code, 302)
        self.assertEqual(login_resp.headers['Location'], auth_query)

        # GET consent screen renders client name and username
        consent_get = self.anon.get(auth_query)
        self.assertEqual(consent_get.status_code, 200)
        self.assertContains(consent_get, 'Claude.ai')
        self.assertContains(consent_get, 'alice')

        # Deny decision redirects with access_denied
        deny_resp = self.anon.post(
            '/oauth/authorize',
            data={
                'response_type': 'code',
                'client_id': client_id,
                'redirect_uri': redirect_uri,
                'state': 'xyz123',
                'code_challenge': code_challenge,
                'code_challenge_method': 'S256',
                'decision': 'deny',
            },
        )
        self.assertEqual(deny_resp.status_code, 302)
        self.assertEqual(parse_qs(urlparse(deny_resp.headers['Location']).query)['error'], ['access_denied'])

        # Approve decision generates code
        approve_resp = self.anon.post(
            '/oauth/authorize',
            data={
                'response_type': 'code',
                'client_id': client_id,
                'redirect_uri': redirect_uri,
                'state': 'xyz123',
                'code_challenge': code_challenge,
                'code_challenge_method': 'S256',
                'decision': 'approve',
            },
        )
        self.assertEqual(approve_resp.status_code, 302)
        cb_query = parse_qs(urlparse(approve_resp.headers['Location']).query)
        self.assertEqual(cb_query['state'], ['xyz123'])
        auth_code = cb_query['code'][0]

        # 5. Token exchange fails with wrong PKCE verifier
        wrong_tok = self.anon.post(
            '/oauth/token',
            data={
                'grant_type': 'authorization_code',
                'client_id': client_id,
                'code': auth_code,
                'redirect_uri': redirect_uri,
                'code_verifier': 'wrong_verifier_abcdefghijklmnopqrstuvwxyz_0123456789',
            },
        )
        self.assertEqual(wrong_tok.status_code, 400)

        # Correct PKCE verifier succeeds
        tok_resp = self.anon.post(
            '/oauth/token',
            data={
                'grant_type': 'authorization_code',
                'client_id': client_id,
                'code': auth_code,
                'redirect_uri': redirect_uri,
                'code_verifier': code_verifier,
            },
        )
        self.assertEqual(tok_resp.status_code, 200)
        tokens = tok_resp.json()
        access_token = tokens['access_token']
        refresh_token = tokens['refresh_token']

        # Replaying the same authorization code fails
        replay_resp = self.anon.post(
            '/oauth/token',
            data={
                'grant_type': 'authorization_code',
                'client_id': client_id,
                'code': auth_code,
                'redirect_uri': redirect_uri,
                'code_verifier': code_verifier,
            },
        )
        self.assertEqual(replay_resp.status_code, 400)

        # 6. OAuth token isolates user data in /mcp/
        Habito.objects.create(
            numero=201, nombre='Secreto Alice', work_time=20, short_break=5, count=1, type=self.tipo_pomo, orden_n=1, fk_user=self.user1
        )
        Habito.objects.create(
            numero=202, nombre='Secreto Bob', work_time=20, short_break=5, count=1, type=self.tipo_pomo, orden_n=1, fk_user=self.user2
        )

        mcp_list = Client().post(
            '/mcp/',
            data=json.dumps({
                'jsonrpc': '2.0',
                'id': 1,
                'method': 'tools/call',
                'params': {'name': 'list_habits', 'arguments': {}},
            }),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {access_token}',
        )
        self.assertEqual(mcp_list.status_code, 200)
        names = [h['nombre'] for h in json.loads(mcp_list.json()['result']['content'][0]['text'])['habitos']]
        self.assertEqual(names, ['Secreto Alice'])

        # 7. Refresh token rotates access & refresh tokens
        ref_resp = Client().post(
            '/oauth/token',
            data={
                'grant_type': 'refresh_token',
                'client_id': client_id,
                'refresh_token': refresh_token,
            },
        )
        self.assertEqual(ref_resp.status_code, 200)
        new_access = ref_resp.json()['access_token']
        self.assertNotEqual(new_access, access_token)

        # Old access token is deactivated after refresh
        old_rejected = Client().post(
            '/mcp/',
            data=json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {access_token}',
        )
        self.assertEqual(old_rejected.status_code, 401)

        # 8. Revoke token invalidates new_access
        rev_resp = Client().post('/oauth/revoke', data={'token': new_access})
        self.assertEqual(rev_resp.status_code, 200)
        revoked_call = Client().post(
            '/mcp/',
            data=json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {new_access}',
        )
        self.assertEqual(revoked_call.status_code, 401)
