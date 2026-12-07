import json

from django.http import JsonResponse

from user_app.auth import api_login_required

from .services import (
    ServiceError,
    archive_habito_for_user,
    complete_habito_for_user,
    create_baul_for_user,
    create_or_update_habito,
    create_tag_for_user,
    delete_baul_for_user,
    delete_habito_for_user,
    delete_historial_for_user,
    delete_tag_for_user,
    edit_historial_duration_for_user,
    ensure_default_tipos_habitos,
    get_global_historial_for_user,
    get_habito_detail,
    get_habito_historial_for_user,
    get_statistics_for_user,
    get_today_summary,
    get_user_config_data,
    list_baules_for_user,
    list_habitos_filtered,
    list_tags_for_user,
    parse_int,
    reorder_habitos_for_user,
    serialize_historial_item,
    toggle_subtarea_for_user,
    update_baul_for_user,
    update_tag_for_user,
    update_user_config_data,
)


def _json_body(request):
    try:
        return json.loads(request.body or b'{}')
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ServiceError('Cuerpo JSON inválido.', 400) from exc


def _error_response(exc):
    return JsonResponse({'error': exc.message}, status=exc.status_code)


@api_login_required
def today_view(request):
    if request.method != 'GET':
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    summary = get_today_summary(request.user)
    summary['user_config'] = get_user_config_data(request.user)
    return JsonResponse(summary)


@api_login_required
def habitos_collection_view(request):
    if request.method == 'GET':
        try:
            habitos = list_habitos_filtered(
                request.user,
                archivado=request.GET.get('archivado', 'false'),
                favorito=request.GET.get('favorito'),
                tag_id=request.GET.get('tag_id'),
                baul_id=request.GET.get('baul_id'),
                dia=request.GET.get('dia'),
                query=request.GET.get('q'),
            )
            return JsonResponse({'count': len(habitos), 'habitos': habitos})
        except ServiceError as exc:
            return _error_response(exc)

    if request.method == 'POST':
        try:
            data = _json_body(request)
            habito = create_or_update_habito(request.user, data, habito_id=None, partial=False)
            return JsonResponse({'status': 'success', 'habito': habito.obtener_valores()}, status=201)
        except ServiceError as exc:
            return _error_response(exc)

    return JsonResponse({'error': 'Método no permitido'}, status=405)


@api_login_required
def habito_detail_view(request, habito_id):
    if request.method == 'GET':
        try:
            limit = parse_int(request.GET.get('historial_limit'), default=20, field_name='historial_limit')
            detail = get_habito_detail(request.user, habito_id, historial_limit=limit)
            return JsonResponse({'habito': detail})
        except ServiceError as exc:
            return _error_response(exc)

    if request.method in ('PATCH', 'PUT'):
        try:
            data = _json_body(request)
            habito = create_or_update_habito(
                request.user,
                data,
                habito_id=habito_id,
                partial=(request.method == 'PATCH'),
            )
            return JsonResponse({'status': 'success', 'habito': habito.obtener_valores()})
        except ServiceError as exc:
            return _error_response(exc)

    if request.method == 'DELETE':
        try:
            delete_habito_for_user(request.user, habito_id)
            return JsonResponse({'status': 'success'})
        except ServiceError as exc:
            return _error_response(exc)

    return JsonResponse({'error': 'Método no permitido'}, status=405)


@api_login_required
def habito_archive_view(request, habito_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    try:
        data = _json_body(request)
        archivado = data.get('archivado')
        baul_id = data.get('baul_id') if 'baul_id' in data else data.get('baul')
        habito = archive_habito_for_user(request.user, habito_id, archivado=archivado, baul_id=baul_id)
        return JsonResponse({'status': 'success', 'habito': habito.obtener_valores()})
    except ServiceError as exc:
        return _error_response(exc)


@api_login_required
def habitos_reorder_view(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    try:
        data = _json_body(request)
        ids = data if isinstance(data, list) else data.get('habito_ids', data.get('ids'))
        updated = reorder_habitos_for_user(request.user, ids)
        return JsonResponse({'status': 'success', 'updated': updated})
    except ServiceError as exc:
        return _error_response(exc)


@api_login_required
def habito_complete_view(request, habito_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    try:
        data = _json_body(request)
        historial = complete_habito_for_user(
            request.user,
            habito_id,
            fecha_inicio_str=data.get('fecha_inicio') or data.get('fechaInicio'),
            fecha_fin_str=data.get('fecha_fin') or data.get('fechaFin'),
            duracion_minutos=data.get('duracion_minutos'),
            duracion_descanso_minutos=data.get('duracion_descanso_minutos', data.get('duracionDescanso', 0)),
        )
        return JsonResponse(
            {
                'status': 'success',
                'historial': serialize_historial_item(historial),
                'racha': historial.fk_habito.racha_dias(),
            },
            status=201,
        )
    except ServiceError as exc:
        return _error_response(exc)


@api_login_required
def habito_historial_view(request, habito_id):
    if request.method != 'GET':
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    try:
        result = get_habito_historial_for_user(
            request.user,
            habito_id,
            fecha_inicio=request.GET.get('fecha_inicio'),
            fecha_fin=request.GET.get('fecha_fin'),
            limit=request.GET.get('limit', 100),
        )
        return JsonResponse(result)
    except ServiceError as exc:
        return _error_response(exc)


@api_login_required
def habito_historial_duration_view(request, habito_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    try:
        data = _json_body(request)
        habito, registro = edit_historial_duration_for_user(
            request.user,
            habito_id,
            data.get('fecha'),
            horas=data.get('horas', 0),
            minutos=data.get('minutos', 0),
            segundos=data.get('segundos', 0),
        )
        return JsonResponse(
            {
                'status': 'success',
                'habito': habito.obtener_valores(),
                'historial': serialize_historial_item(registro),
            }
        )
    except ServiceError as exc:
        return _error_response(exc)


@api_login_required
def global_historial_view(request):
    if request.method != 'GET':
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    try:
        result = get_global_historial_for_user(
            request.user,
            fecha_inicio=request.GET.get('fecha_inicio'),
            fecha_fin=request.GET.get('fecha_fin'),
            habito_id=request.GET.get('habito_id'),
            tag_id=request.GET.get('tag_id'),
            limit=request.GET.get('limit', 100),
        )
        return JsonResponse(result)
    except ServiceError as exc:
        return _error_response(exc)


@api_login_required
def historial_detail_view(request, historial_id):
    if request.method != 'DELETE':
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    try:
        delete_historial_for_user(request.user, historial_id)
        return JsonResponse({'status': 'success'})
    except ServiceError as exc:
        return _error_response(exc)


@api_login_required
def subtarea_toggle_view(request, subtarea_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    try:
        return JsonResponse(toggle_subtarea_for_user(request.user, subtarea_id))
    except ServiceError as exc:
        return _error_response(exc)


@api_login_required
def tags_collection_view(request):
    if request.method == 'GET':
        return JsonResponse({'tags': list_tags_for_user(request.user)})
    if request.method == 'POST':
        try:
            data = _json_body(request)
            tag = create_tag_for_user(
                request.user,
                data.get('nombre'),
                descripcion=data.get('descripcion', ''),
                color=data.get('color', '#CCCCCC'),
            )
            return JsonResponse({'status': 'success', 'tag': tag}, status=201)
        except ServiceError as exc:
            return _error_response(exc)
    return JsonResponse({'error': 'Método no permitido'}, status=405)


@api_login_required
def tag_detail_view(request, tag_id):
    if request.method in ('PATCH', 'PUT'):
        try:
            data = _json_body(request)
            tag = update_tag_for_user(
                request.user,
                tag_id,
                nombre=data.get('nombre'),
                descripcion=data.get('descripcion'),
                color=data.get('color'),
            )
            return JsonResponse({'status': 'success', 'tag': tag})
        except ServiceError as exc:
            return _error_response(exc)
    if request.method == 'DELETE':
        try:
            delete_tag_for_user(request.user, tag_id)
            return JsonResponse({'status': 'success'})
        except ServiceError as exc:
            return _error_response(exc)
    return JsonResponse({'error': 'Método no permitido'}, status=405)


@api_login_required
def baules_collection_view(request):
    if request.method == 'GET':
        return JsonResponse({'baules': list_baules_for_user(request.user)})
    if request.method == 'POST':
        try:
            data = _json_body(request)
            baul = create_baul_for_user(request.user, data.get('nombre'), color=data.get('color', '#FFFFFF'))
            return JsonResponse({'status': 'success', 'baul': baul}, status=201)
        except ServiceError as exc:
            return _error_response(exc)
    return JsonResponse({'error': 'Método no permitido'}, status=405)


@api_login_required
def baul_detail_view(request, baul_id):
    if request.method in ('PATCH', 'PUT'):
        try:
            data = _json_body(request)
            baul = update_baul_for_user(
                request.user,
                baul_id,
                nombre=data.get('nombre'),
                color=data.get('color'),
            )
            return JsonResponse({'status': 'success', 'baul': baul})
        except ServiceError as exc:
            return _error_response(exc)
    if request.method == 'DELETE':
        try:
            delete_baul_for_user(request.user, baul_id)
            return JsonResponse({'status': 'success'})
        except ServiceError as exc:
            return _error_response(exc)
    return JsonResponse({'error': 'Método no permitido'}, status=405)


@api_login_required
def tipos_list_view(request):
    if request.method != 'GET':
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    tipos = ensure_default_tipos_habitos()
    return JsonResponse({'tipos': [{'id': t.id, 'numero': t.numero, 'nombre': t.nombre} for t in tipos]})


@api_login_required
def stats_view(request):
    if request.method != 'GET':
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    try:
        periodo = request.GET.get('periodo', 30)
        tag_id = request.GET.get('tag_id') or request.GET.get('tag')
        return JsonResponse(get_statistics_for_user(request.user, periodo=periodo, tag_id=tag_id))
    except ServiceError as exc:
        return _error_response(exc)


@api_login_required
def user_config_view(request):
    if request.method == 'GET':
        return JsonResponse({'status': 'success', **get_user_config_data(request.user)})
    if request.method in ('PATCH', 'POST', 'PUT'):
        try:
            data = _json_body(request)
            cfg = update_user_config_data(
                request.user,
                inicio_dia=data.get('inicio_dia'),
                fin_dia=data.get('fin_dia'),
            )
            return JsonResponse({'status': 'success', **cfg})
        except ServiceError as exc:
            return _error_response(exc)
    return JsonResponse({'error': 'Método no permitido'}, status=405)


def openapi_schema_view(request):
    """Devuelve especificación OpenAPI 3.1 lista para ChatGPT Custom GPT Actions y clientes REST."""
    base_url = f"{request.scheme}://{request.get_host()}"
    spec = {
        'openapi': '3.1.0',
        'info': {
            'title': 'App Hábitos API v1',
            'version': '1.0.0',
            'description': 'API REST para gestionar hábitos, historial, subtareas, tags, baúles y estadísticas.',
        },
        'servers': [{'url': base_url}],
        'components': {
            'securitySchemes': {
                'bearerAuth': {
                    'type': 'http',
                    'scheme': 'bearer',
                    'description': 'ApiToken obtenido con /users/api/auth/token/ o manage.py create_api_token',
                }
            }
        },
        'security': [{'bearerAuth': []}],
        'paths': {
            '/api/v1/today/': {
                'get': {
                    'operationId': 'getTodaySummary',
                    'summary': 'Resumen del día (pendientes, completados, tiempos y rachas)',
                    'responses': {'200': {'description': 'Resumen diario'}},
                }
            },
            '/api/v1/habitos/': {
                'get': {
                    'operationId': 'listHabits',
                    'summary': 'Listar hábitos con filtros opcionales',
                    'parameters': [
                        {'name': 'archivado', 'in': 'query', 'schema': {'type': 'string', 'enum': ['false', 'true', 'all']}},
                        {'name': 'favorito', 'in': 'query', 'schema': {'type': 'boolean'}},
                        {'name': 'tag_id', 'in': 'query', 'schema': {'type': 'integer'}},
                        {'name': 'baul_id', 'in': 'query', 'schema': {'type': 'integer'}},
                        {'name': 'dia', 'in': 'query', 'schema': {'type': 'integer'}},
                        {'name': 'q', 'in': 'query', 'schema': {'type': 'string'}},
                    ],
                    'responses': {'200': {'description': 'Lista de hábitos'}},
                },
                'post': {
                    'operationId': 'createHabit',
                    'summary': 'Crear un nuevo hábito',
                    'requestBody': {
                        'required': True,
                        'content': {
                            'application/json': {
                                'schema': {
                                    'type': 'object',
                                    'required': ['nombre'],
                                    'properties': {
                                        'nombre': {'type': 'string'},
                                        'comentarios': {'type': 'string'},
                                        'type': {'type': 'integer', 'description': '1=Pomodoro, 2=Checker, 3=StopWatch'},
                                        'work_time': {'type': 'integer'},
                                        'short_break': {'type': 'integer'},
                                        'count': {'type': 'integer'},
                                        'color': {'type': 'string'},
                                        'objetivo': {'type': 'integer'},
                                        'dias_seleccionados': {'type': 'string'},
                                        'tags': {'type': 'array', 'items': {'type': 'integer'}},
                                        'subtareas': {'type': 'array', 'items': {'type': 'object'}},
                                        'hora_inicio': {'type': 'string'},
                                        'hora_limite': {'type': 'string'},
                                        'es_favorito': {'type': 'boolean'},
                                        'reminder_hora': {'type': 'integer'},
                                        'reminder_minuto': {'type': 'integer'},
                                        'reminder_enabled': {'type': 'boolean'},
                                    },
                                }
                            }
                        },
                    },
                    'responses': {'201': {'description': 'Hábito creado'}},
                },
            },
            '/api/v1/habitos/{habito_id}/': {
                'get': {
                    'operationId': 'getHabitDetail',
                    'summary': 'Detalle de un hábito e historial reciente',
                    'parameters': [{'name': 'habito_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}],
                    'responses': {'200': {'description': 'Detalle del hábito'}},
                },
                'patch': {
                    'operationId': 'updateHabit',
                    'summary': 'Actualizar parcialmente la configuración de un hábito',
                    'parameters': [{'name': 'habito_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}],
                    'requestBody': {'required': True, 'content': {'application/json': {'schema': {'type': 'object'}}}},
                    'responses': {'200': {'description': 'Hábito actualizado'}},
                },
                'delete': {
                    'operationId': 'deleteHabit',
                    'summary': 'Eliminar un hábito',
                    'parameters': [{'name': 'habito_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}],
                    'responses': {'200': {'description': 'Hábito eliminado'}},
                },
            },
            '/api/v1/habitos/{habito_id}/archive/': {
                'post': {
                    'operationId': 'archiveHabit',
                    'summary': 'Archivar o desarchivar un hábito',
                    'parameters': [{'name': 'habito_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}],
                    'requestBody': {'content': {'application/json': {'schema': {'type': 'object'}}}},
                    'responses': {'200': {'description': 'Estado actualizado'}},
                }
            },
            '/api/v1/habitos/{habito_id}/complete/': {
                'post': {
                    'operationId': 'completeHabit',
                    'summary': 'Registrar completado de un hábito en el historial',
                    'parameters': [{'name': 'habito_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}],
                    'requestBody': {'content': {'application/json': {'schema': {'type': 'object'}}}},
                    'responses': {'201': {'description': 'Registro creado'}},
                }
            },
            '/api/v1/habitos/{habito_id}/historial/': {
                'get': {
                    'operationId': 'getHabitHistory',
                    'summary': 'Consultar el historial de un hábito',
                    'parameters': [
                        {'name': 'habito_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}},
                        {'name': 'fecha_inicio', 'in': 'query', 'schema': {'type': 'string'}},
                        {'name': 'fecha_fin', 'in': 'query', 'schema': {'type': 'string'}},
                        {'name': 'limit', 'in': 'query', 'schema': {'type': 'integer'}},
                    ],
                    'responses': {'200': {'description': 'Historial del hábito'}},
                }
            },
            '/api/v1/habitos/{habito_id}/historial/duration/': {
                'post': {
                    'operationId': 'editHabitHistoryDuration',
                    'summary': 'Editar o registrar la duración de un hábito en una fecha',
                    'parameters': [{'name': 'habito_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}],
                    'requestBody': {'required': True, 'content': {'application/json': {'schema': {'type': 'object'}}}},
                    'responses': {'200': {'description': 'Duración actualizada'}},
                }
            },
            '/api/v1/historial/': {
                'get': {
                    'operationId': 'getGlobalHistory',
                    'summary': 'Consultar historial global filtrado por fechas, hábito o tag',
                    'parameters': [
                        {'name': 'fecha_inicio', 'in': 'query', 'schema': {'type': 'string'}},
                        {'name': 'fecha_fin', 'in': 'query', 'schema': {'type': 'string'}},
                        {'name': 'habito_id', 'in': 'query', 'schema': {'type': 'integer'}},
                        {'name': 'tag_id', 'in': 'query', 'schema': {'type': 'integer'}},
                        {'name': 'limit', 'in': 'query', 'schema': {'type': 'integer'}},
                    ],
                    'responses': {'200': {'description': 'Historial global'}},
                }
            },
            '/api/v1/tags/': {
                'get': {'operationId': 'listTags', 'summary': 'Listar tags', 'responses': {'200': {'description': 'Tags'}}},
                'post': {'operationId': 'createTag', 'summary': 'Crear tag', 'responses': {'201': {'description': 'Tag creado'}}},
            },
            '/api/v1/baules/': {
                'get': {'operationId': 'listBaules', 'summary': 'Listar baúles', 'responses': {'200': {'description': 'Baúles'}}},
                'post': {'operationId': 'createBaul', 'summary': 'Crear baúl', 'responses': {'201': {'description': 'Baúl creado'}}},
            },
            '/api/v1/stats/': {
                'get': {
                    'operationId': 'getStatistics',
                    'summary': 'Obtener estadísticas de tiempo, distribución, tendencia y regularidad',
                    'parameters': [
                        {'name': 'periodo', 'in': 'query', 'schema': {'type': 'string'}},
                        {'name': 'tag_id', 'in': 'query', 'schema': {'type': 'integer'}},
                    ],
                    'responses': {'200': {'description': 'Estadísticas'}},
                }
            },
            '/api/v1/user/config/': {
                'get': {'operationId': 'getUserConfig', 'summary': 'Obtener horario del día del usuario', 'responses': {'200': {'description': 'Configuración'}}},
                'patch': {'operationId': 'updateUserConfig', 'summary': 'Actualizar inicio_dia y fin_dia', 'responses': {'200': {'description': 'Actualizado'}}},
            },
        },
    }
    return JsonResponse(spec)
