import json

from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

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

MCP_PROTOCOL_VERSION = '2025-03-26'

TOOLS_SCHEMA = [
    {
        'name': 'get_today_summary',
        'description': 'Obtiene el resumen del día: hábitos pendientes, hábitos completados hoy, tiempo restante, tiempo completado, archivados y horario del usuario.',
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
    {
        'name': 'list_habits',
        'description': 'Lista los hábitos del usuario con filtros opcionales (archivado, favorito, tag_id, baul_id, día de la semana 1..7, búsqueda por texto).',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'archivado': {'type': 'string', 'enum': ['false', 'true', 'all'], 'default': 'false'},
                'favorito': {'type': 'boolean'},
                'tag_id': {'type': 'integer'},
                'baul_id': {'type': 'integer'},
                'dia': {'type': 'integer', 'minimum': 1, 'maximum': 7, 'description': '1=Lunes .. 7=Domingo'},
                'q': {'type': 'string', 'description': 'Texto a buscar en nombre o comentarios'},
            },
        },
    },
    {
        'name': 'get_habit_detail',
        'description': 'Obtiene la configuración completa de un hábito, sus subtareas, tags, estadísticas acumuladas e historial reciente.',
        'inputSchema': {
            'type': 'object',
            'required': ['habito_id'],
            'properties': {
                'habito_id': {'type': 'integer'},
                'historial_limit': {'type': 'integer', 'default': 20},
            },
        },
    },
    {
        'name': 'create_habit',
        'description': 'Crea un nuevo hábito configurado (Pomodoro=1, Checker=2, StopWatch=3) con horario, días, recordatorio, tags y subtareas.',
        'inputSchema': {
            'type': 'object',
            'required': ['nombre'],
            'properties': {
                'nombre': {'type': 'string'},
                'comentarios': {'type': 'string'},
                'type': {'type': 'integer', 'enum': [1, 2, 3], 'default': 2, 'description': '1=Pomodoro, 2=Checker, 3=StopWatch'},
                'work_time': {'type': 'integer', 'description': 'Minutos de trabajo por bloque'},
                'short_break': {'type': 'integer', 'description': 'Minutos de descanso corto'},
                'count': {'type': 'integer', 'description': 'Cantidad de bloques/pomodoros', 'default': 1},
                'color': {'type': 'string', 'default': 'FFFFFF'},
                'objetivo': {'type': 'integer', 'default': 0},
                'dias_seleccionados': {'type': 'string', 'default': '1,2,3,4,5,6,7', 'description': 'Días 1..7 separados por coma'},
                'tags': {'type': 'array', 'items': {'type': 'integer'}},
                'subtareas': {
                    'type': 'array',
                    'items': {
                        'type': 'object',
                        'properties': {'nombre': {'type': 'string'}},
                        'required': ['nombre'],
                    },
                },
                'hora_inicio': {'type': 'string', 'description': 'HH:MM opcional'},
                'hora_limite': {'type': 'string', 'description': 'HH:MM opcional'},
                'es_favorito': {'type': 'boolean', 'default': False},
                'reminder_hora': {'type': 'integer'},
                'reminder_minuto': {'type': 'integer'},
                'reminder_enabled': {'type': 'boolean', 'default': False},
                'checker_time': {'type': 'integer', 'default': 0},
                'baul': {'type': 'integer'},
            },
        },
    },
    {
        'name': 'update_habit',
        'description': 'Actualiza parcialmente la configuración de un hábito existente (solo modifica los campos enviados).',
        'inputSchema': {
            'type': 'object',
            'required': ['habito_id'],
            'properties': {
                'habito_id': {'type': 'integer'},
                'nombre': {'type': 'string'},
                'comentarios': {'type': 'string'},
                'type': {'type': 'integer', 'enum': [1, 2, 3]},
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
                'checker_time': {'type': 'integer'},
                'baul': {'type': 'integer'},
            },
        },
    },
    {
        'name': 'delete_habit',
        'description': 'Elimina permanentemente un hábito y su historial.',
        'inputSchema': {
            'type': 'object',
            'required': ['habito_id'],
            'properties': {'habito_id': {'type': 'integer'}},
        },
    },
    {
        'name': 'archive_habit',
        'description': 'Archiva o desarchiva un hábito (opcionalmente asignándolo a un baúl).',
        'inputSchema': {
            'type': 'object',
            'required': ['habito_id'],
            'properties': {
                'habito_id': {'type': 'integer'},
                'archivado': {'type': 'boolean'},
                'baul_id': {'type': 'integer'},
            },
        },
    },
    {
        'name': 'reorder_habits',
        'description': 'Reordena los hábitos según el orden de la lista de IDs enviada.',
        'inputSchema': {
            'type': 'object',
            'required': ['habito_ids'],
            'properties': {
                'habito_ids': {'type': 'array', 'items': {'type': 'integer'}},
            },
        },
    },
    {
        'name': 'toggle_subtask',
        'description': 'Marca o desmarca una subtarea como completada hoy.',
        'inputSchema': {
            'type': 'object',
            'required': ['subtarea_id'],
            'properties': {'subtarea_id': {'type': 'integer'}},
        },
    },
    {
        'name': 'get_habit_history',
        'description': 'Lee el historial de sesiones de un hábito específico, filtrable por rango de fechas (YYYY-MM-DD).',
        'inputSchema': {
            'type': 'object',
            'required': ['habito_id'],
            'properties': {
                'habito_id': {'type': 'integer'},
                'fecha_inicio': {'type': 'string', 'description': 'YYYY-MM-DD'},
                'fecha_fin': {'type': 'string', 'description': 'YYYY-MM-DD'},
                'limit': {'type': 'integer', 'default': 100},
            },
        },
    },
    {
        'name': 'get_global_history',
        'description': 'Lee el historial global de todos los hábitos del usuario, filtrable por fechas, habito_id o tag_id.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'fecha_inicio': {'type': 'string', 'description': 'YYYY-MM-DD'},
                'fecha_fin': {'type': 'string', 'description': 'YYYY-MM-DD'},
                'habito_id': {'type': 'integer'},
                'tag_id': {'type': 'integer'},
                'limit': {'type': 'integer', 'default': 100},
            },
        },
    },
    {
        'name': 'log_habit_completion',
        'description': 'Registra un hábito como completado en el historial y actualiza racha y estadísticas de tags.',
        'inputSchema': {
            'type': 'object',
            'required': ['habito_id'],
            'properties': {
                'habito_id': {'type': 'integer'},
                'fecha_inicio': {'type': 'string', 'description': 'ISO 8601 opcional'},
                'fecha_fin': {'type': 'string', 'description': 'ISO 8601 opcional'},
                'duracion_minutos': {'type': 'number'},
                'duracion_descanso_minutos': {'type': 'number', 'default': 0},
            },
        },
    },
    {
        'name': 'edit_habit_history_duration',
        'description': 'Crea o edita la duración registrada de un hábito en una fecha específica (YYYY-MM-DD).',
        'inputSchema': {
            'type': 'object',
            'required': ['habito_id', 'fecha'],
            'properties': {
                'habito_id': {'type': 'integer'},
                'fecha': {'type': 'string', 'description': 'YYYY-MM-DD'},
                'horas': {'type': 'integer', 'default': 0},
                'minutos': {'type': 'integer', 'default': 0},
                'segundos': {'type': 'integer', 'default': 0},
            },
        },
    },
    {
        'name': 'delete_habit_history',
        'description': 'Elimina un registro puntual del historial y descuenta su tiempo de las estadísticas.',
        'inputSchema': {
            'type': 'object',
            'required': ['historial_id'],
            'properties': {'historial_id': {'type': 'integer'}},
        },
    },
    {
        'name': 'list_tags',
        'description': 'Lista todos los tags del usuario.',
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
    {
        'name': 'create_tag',
        'description': 'Crea un nuevo tag para categorizar hábitos.',
        'inputSchema': {
            'type': 'object',
            'required': ['nombre'],
            'properties': {
                'nombre': {'type': 'string'},
                'descripcion': {'type': 'string', 'default': ''},
                'color': {'type': 'string', 'default': '#CCCCCC'},
            },
        },
    },
    {
        'name': 'update_tag',
        'description': 'Edita un tag existente.',
        'inputSchema': {
            'type': 'object',
            'required': ['tag_id'],
            'properties': {
                'tag_id': {'type': 'integer'},
                'nombre': {'type': 'string'},
                'descripcion': {'type': 'string'},
                'color': {'type': 'string'},
            },
        },
    },
    {
        'name': 'delete_tag',
        'description': 'Elimina un tag del usuario.',
        'inputSchema': {
            'type': 'object',
            'required': ['tag_id'],
            'properties': {'tag_id': {'type': 'integer'}},
        },
    },
    {
        'name': 'list_baules',
        'description': 'Lista los baúles (carpetas de hábitos archivados) del usuario.',
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
    {
        'name': 'create_baul',
        'description': 'Crea un nuevo baúl para organizar hábitos archivados.',
        'inputSchema': {
            'type': 'object',
            'required': ['nombre'],
            'properties': {
                'nombre': {'type': 'string'},
                'color': {'type': 'string', 'default': '#FFFFFF'},
            },
        },
    },
    {
        'name': 'update_baul',
        'description': 'Edita un baúl existente.',
        'inputSchema': {
            'type': 'object',
            'required': ['baul_id'],
            'properties': {
                'baul_id': {'type': 'integer'},
                'nombre': {'type': 'string'},
                'color': {'type': 'string'},
            },
        },
    },
    {
        'name': 'delete_baul',
        'description': 'Elimina un baúl del usuario.',
        'inputSchema': {
            'type': 'object',
            'required': ['baul_id'],
            'properties': {'baul_id': {'type': 'integer'}},
        },
    },
    {
        'name': 'get_statistics',
        'description': 'Obtiene estadísticas de tiempo, distribución por tags, tendencia temporal, comparación por día de la semana y regularidad real.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'periodo': {'type': 'string', 'default': '30', 'description': "Días (ej. '7', '30', '90') o 'all'"},
                'tag_id': {'type': 'integer'},
            },
        },
    },
    {
        'name': 'get_user_config',
        'description': 'Obtiene la configuración de inicio y fin del día del usuario.',
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
    {
        'name': 'update_user_config',
        'description': 'Actualiza la hora de inicio y/o fin del día del usuario (HH:MM).',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'inicio_dia': {'type': 'string', 'description': 'HH:MM'},
                'fin_dia': {'type': 'string', 'description': 'HH:MM'},
            },
        },
    },
    {
        'name': 'list_habit_types',
        'description': 'Lista los tipos de hábitos disponibles (1=Pomodoro, 2=Checker, 3=StopWatch).',
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
]

RESOURCES_LIST = [
    {
        'uri': 'habitos://today',
        'name': 'Resumen de hoy',
        'description': 'Hábitos pendientes, completados hoy, tiempos y horario del usuario.',
        'mimeType': 'application/json',
    },
    {
        'uri': 'habitos://habits',
        'name': 'Todos los hábitos activos',
        'description': 'Lista completa de hábitos activos configurados.',
        'mimeType': 'application/json',
    },
    {
        'uri': 'habitos://tags',
        'name': 'Tags del usuario',
        'description': 'Lista de tags disponibles para categorización.',
        'mimeType': 'application/json',
    },
    {
        'uri': 'habitos://stats/30d',
        'name': 'Estadísticas últimos 30 días',
        'description': 'Resumen de productividad, distribución, tendencia y regularidad de los últimos 30 días.',
        'mimeType': 'application/json',
    },
]

PROMPTS_LIST = [
    {
        'name': 'daily_review',
        'description': 'Revisión diaria de hábitos pendientes, completados y tiempo restante.',
        'arguments': [],
    },
    {
        'name': 'weekly_coaching',
        'description': 'Análisis de historial y estadísticas de la última semana con recomendaciones accionables.',
        'arguments': [
            {'name': 'dias', 'description': 'Cantidad de días a analizar (por defecto 7)', 'required': False},
        ],
    },
    {
        'name': 'habit_plan_builder',
        'description': 'Diseña y configura un nuevo hábito o rutina completa según el objetivo del usuario.',
        'arguments': [
            {'name': 'objetivo', 'description': 'Objetivo o meta que desea lograr el usuario', 'required': True},
        ],
    },
]


def _execute_tool(user, name, args):
    args = args or {}
    if name == 'get_today_summary':
        data = get_today_summary(user)
        data['user_config'] = get_user_config_data(user)
        return data
    if name == 'list_habits':
        habitos = list_habitos_filtered(
            user,
            archivado=args.get('archivado', 'false'),
            favorito=args.get('favorito'),
            tag_id=args.get('tag_id'),
            baul_id=args.get('baul_id'),
            dia=args.get('dia'),
            query=args.get('q'),
        )
        return {'count': len(habitos), 'habitos': habitos}
    if name == 'get_habit_detail':
        hid = parse_int(args.get('habito_id'), field_name='habito_id')
        limit = parse_int(args.get('historial_limit'), default=20, field_name='historial_limit')
        return get_habito_detail(user, hid, historial_limit=limit)
    if name == 'create_habit':
        habito = create_or_update_habito(user, args, habito_id=None, partial=False)
        return {'status': 'success', 'habito': habito.obtener_valores()}
    if name == 'update_habit':
        hid = parse_int(args.get('habito_id'), field_name='habito_id')
        if hid is None:
            raise ServiceError("El campo 'habito_id' es obligatorio.", 400)
        patch_data = {k: v for k, v in args.items() if k != 'habito_id'}
        habito = create_or_update_habito(user, patch_data, habito_id=hid, partial=True)
        return {'status': 'success', 'habito': habito.obtener_valores()}
    if name == 'delete_habit':
        hid = parse_int(args.get('habito_id'), field_name='habito_id')
        delete_habito_for_user(user, hid)
        return {'status': 'success', 'deleted_id': hid}
    if name == 'archive_habit':
        hid = parse_int(args.get('habito_id'), field_name='habito_id')
        habito = archive_habito_for_user(user, hid, archivado=args.get('archivado'), baul_id=args.get('baul_id'))
        return {'status': 'success', 'habito': habito.obtener_valores()}
    if name == 'reorder_habits':
        updated = reorder_habitos_for_user(user, args.get('habito_ids'))
        return {'status': 'success', 'updated': updated}
    if name == 'toggle_subtask':
        sid = parse_int(args.get('subtarea_id'), field_name='subtarea_id')
        return toggle_subtarea_for_user(user, sid)
    if name == 'get_habit_history':
        hid = parse_int(args.get('habito_id'), field_name='habito_id')
        return get_habito_historial_for_user(
            user,
            hid,
            fecha_inicio=args.get('fecha_inicio'),
            fecha_fin=args.get('fecha_fin'),
            limit=args.get('limit', 100),
        )
    if name == 'get_global_history':
        return get_global_historial_for_user(
            user,
            fecha_inicio=args.get('fecha_inicio'),
            fecha_fin=args.get('fecha_fin'),
            habito_id=args.get('habito_id'),
            tag_id=args.get('tag_id'),
            limit=args.get('limit', 100),
        )
    if name == 'log_habit_completion':
        hid = parse_int(args.get('habito_id'), field_name='habito_id')
        hist = complete_habito_for_user(
            user,
            hid,
            fecha_inicio_str=args.get('fecha_inicio'),
            fecha_fin_str=args.get('fecha_fin'),
            duracion_minutos=args.get('duracion_minutos'),
            duracion_descanso_minutos=args.get('duracion_descanso_minutos', 0),
        )
        return {
            'status': 'success',
            'historial': serialize_historial_item(hist),
            'racha': hist.fk_habito.racha_dias(),
        }
    if name == 'edit_habit_history_duration':
        hid = parse_int(args.get('habito_id'), field_name='habito_id')
        habito, reg = edit_historial_duration_for_user(
            user,
            hid,
            args.get('fecha'),
            horas=args.get('horas', 0),
            minutos=args.get('minutos', 0),
            segundos=args.get('segundos', 0),
        )
        return {'status': 'success', 'habito': habito.obtener_valores(), 'historial': serialize_historial_item(reg)}
    if name == 'delete_habit_history':
        hist_id = parse_int(args.get('historial_id'), field_name='historial_id')
        delete_historial_for_user(user, hist_id)
        return {'status': 'success', 'deleted_id': hist_id}
    if name == 'list_tags':
        return {'tags': list_tags_for_user(user)}
    if name == 'create_tag':
        return {'status': 'success', 'tag': create_tag_for_user(user, args.get('nombre'), args.get('descripcion', ''), args.get('color', '#CCCCCC'))}
    if name == 'update_tag':
        tid = parse_int(args.get('tag_id'), field_name='tag_id')
        return {'status': 'success', 'tag': update_tag_for_user(user, tid, args.get('nombre'), args.get('descripcion'), args.get('color'))}
    if name == 'delete_tag':
        tid = parse_int(args.get('tag_id'), field_name='tag_id')
        delete_tag_for_user(user, tid)
        return {'status': 'success', 'deleted_id': tid}
    if name == 'list_baules':
        return {'baules': list_baules_for_user(user)}
    if name == 'create_baul':
        return {'status': 'success', 'baul': create_baul_for_user(user, args.get('nombre'), args.get('color', '#FFFFFF'))}
    if name == 'update_baul':
        bid = parse_int(args.get('baul_id'), field_name='baul_id')
        return {'status': 'success', 'baul': update_baul_for_user(user, bid, args.get('nombre'), args.get('color'))}
    if name == 'delete_baul':
        bid = parse_int(args.get('baul_id'), field_name='baul_id')
        delete_baul_for_user(user, bid)
        return {'status': 'success', 'deleted_id': bid}
    if name == 'get_statistics':
        return get_statistics_for_user(user, periodo=args.get('periodo', 30), tag_id=args.get('tag_id'))
    if name == 'get_user_config':
        return get_user_config_data(user)
    if name == 'update_user_config':
        return update_user_config_data(user, inicio_dia=args.get('inicio_dia'), fin_dia=args.get('fin_dia'))
    if name == 'list_habit_types':
        tipos = ensure_default_tipos_habitos()
        return {'tipos': [{'id': t.id, 'numero': t.numero, 'nombre': t.nombre} for t in tipos]}

    raise ServiceError(f"Tool desconocida: '{name}'", 404)


def _read_resource(user, uri):
    if uri == 'habitos://today':
        payload = get_today_summary(user)
    elif uri == 'habitos://habits':
        payload = {'habitos': list_habitos_filtered(user, archivado='false')}
    elif uri == 'habitos://tags':
        payload = {'tags': list_tags_for_user(user)}
    elif uri == 'habitos://stats/30d':
        payload = get_statistics_for_user(user, periodo=30)
    else:
        raise ServiceError(f"Resource no encontrado: '{uri}'", 404)
    return [{'uri': uri, 'mimeType': 'application/json', 'text': json.dumps(payload, ensure_ascii=False, indent=2)}]


def _get_prompt(name, args):
    args = args or {}
    if name == 'daily_review':
        text = (
            'Usa `get_today_summary` y `get_user_config` para revisar los hábitos pendientes y completados de hoy. '
            'Resume prioridades, rachas en riesgo y calcula si el tiempo restante del día alcanza para completarlos.'
        )
        return {'description': 'Revisión diaria de hábitos', 'messages': [{'role': 'user', 'content': {'type': 'text', 'text': text}}]}
    if name == 'weekly_coaching':
        dias = args.get('dias', '7')
        text = (
            f'Consulta `get_statistics` con periodo={dias} y `get_global_history` de los últimos {dias} días. '
            'Identifica tendencias por tag, días más productivos, hábitos irregulares y propón 3 mejoras concretas.'
        )
        return {'description': 'Coaching semanal', 'messages': [{'role': 'user', 'content': {'type': 'text', 'text': text}}]}
    if name == 'habit_plan_builder':
        objetivo = args.get('objetivo', 'mejorar mis hábitos diarios')
        text = (
            f'El usuario quiere lograr: "{objetivo}". Primero consulta `list_tags` y `list_habits` para evitar duplicados '
            'y luego propón una configuración concreta (nombre, tipo Pomodoro/Checker/StopWatch, días, horarios y subtareas) '
            'antes de llamar a `create_habit`.'
        )
        return {'description': 'Constructor de plan de hábitos', 'messages': [{'role': 'user', 'content': {'type': 'text', 'text': text}}]}
    raise ServiceError(f"Prompt no encontrado: '{name}'", 404)


def _rpc_result(rpc_id, result):
    return {'jsonrpc': '2.0', 'id': rpc_id, 'result': result}


def _rpc_error(rpc_id, code, message):
    return {'jsonrpc': '2.0', 'id': rpc_id, 'error': {'code': code, 'message': message}}


def _handle_rpc_message(request, msg):
    if not isinstance(msg, dict) or msg.get('jsonrpc') != '2.0':
        return _rpc_error(None, -32600, 'Invalid Request')

    rpc_id = msg.get('id')
    method = msg.get('method')
    params = msg.get('params') or {}

    if method == 'notifications/initialized' or rpc_id is None and method and method.startswith('notifications/'):
        return None

    if method == 'initialize':
        client_version = params.get('protocolVersion') or MCP_PROTOCOL_VERSION
        return _rpc_result(
            rpc_id,
            {
                'protocolVersion': client_version if client_version in ('2024-11-05', '2025-03-26', '2025-06-18') else MCP_PROTOCOL_VERSION,
                'capabilities': {
                    'tools': {'listChanged': False},
                    'resources': {'subscribe': False, 'listChanged': False},
                    'prompts': {'listChanged': False},
                },
                'serverInfo': {'name': 'habitos-mcp', 'version': '1.0.0'},
            },
        )

    if method == 'ping':
        return _rpc_result(rpc_id, {})

    if method == 'tools/list':
        return _rpc_result(rpc_id, {'tools': TOOLS_SCHEMA})

    if method == 'tools/call':
        tool_name = params.get('name')
        tool_args = params.get('arguments') or {}
        try:
            data = _execute_tool(request.user, tool_name, tool_args)
            return _rpc_result(
                rpc_id,
                {
                    'content': [{'type': 'text', 'text': json.dumps(data, ensure_ascii=False, indent=2)}],
                    'isError': False,
                },
            )
        except ServiceError as exc:
            return _rpc_result(
                rpc_id,
                {
                    'content': [{'type': 'text', 'text': exc.message}],
                    'isError': True,
                },
            )
        except Exception as exc:
            return _rpc_result(
                rpc_id,
                {
                    'content': [{'type': 'text', 'text': f'Error interno: {exc}'}],
                    'isError': True,
                },
            )

    if method == 'resources/list':
        return _rpc_result(rpc_id, {'resources': RESOURCES_LIST})

    if method == 'resources/read':
        uri = params.get('uri')
        try:
            contents = _read_resource(request.user, uri)
            return _rpc_result(rpc_id, {'contents': contents})
        except ServiceError as exc:
            return _rpc_error(rpc_id, -32002, exc.message)

    if method == 'prompts/list':
        return _rpc_result(rpc_id, {'prompts': PROMPTS_LIST})

    if method == 'prompts/get':
        prompt_name = params.get('name')
        try:
            result = _get_prompt(prompt_name, params.get('arguments') or {})
            return _rpc_result(rpc_id, result)
        except ServiceError as exc:
            return _rpc_error(rpc_id, -32602, exc.message)

    return _rpc_error(rpc_id, -32601, f"Método no soportado: '{method}'")


def _add_cors_headers(response):
    response['Access-Control-Allow-Origin'] = '*'
    response['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
    response['Access-Control-Allow-Headers'] = 'Authorization, Content-Type, Accept, Mcp-Session-Id'
    return response


@csrf_exempt
def mcp_endpoint(request):
    """
    Endpoint MCP Streamable HTTP (JSON-RPC 2.0) compatible con Claude y ChatGPT.
    Autenticación vía Authorization: Bearer <api_token>.
    """
    if request.method == 'OPTIONS':
        return _add_cors_headers(HttpResponse(status=204))

    if getattr(request, '_invalid_bearer_token', False) or not getattr(request, 'user', None) or not request.user.is_authenticated:
        resp = JsonResponse(
            {
                'jsonrpc': '2.0',
                'id': None,
                'error': {'code': -32001, 'message': 'No autorizado. Se requiere Authorization: Bearer <token>'},
            },
            status=401,
        )
        origin = f"{request.scheme}://{request.get_host()}"
        resp['WWW-Authenticate'] = (
            f'Bearer realm="Habitos MCP", '
            f'resource_metadata="{origin}/.well-known/oauth-protected-resource"'
        )
        return _add_cors_headers(resp)

    if request.method == 'GET':
        return _add_cors_headers(
            JsonResponse(
                {
                    'name': 'habitos-mcp',
                    'version': '1.0.0',
                    'protocolVersion': MCP_PROTOCOL_VERSION,
                    'transport': 'streamable-http',
                    'tools_count': len(TOOLS_SCHEMA),
                }
            )
        )

    if request.method != 'POST':
        return _add_cors_headers(JsonResponse({'error': 'Método no permitido'}, status=405))

    try:
        payload = json.loads(request.body or b'{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _add_cors_headers(
            JsonResponse(_rpc_error(None, -32700, 'Parse error'), status=400)
        )

    if isinstance(payload, list):
        responses = []
        for item in payload:
            res = _handle_rpc_message(request, item)
            if res is not None:
                responses.append(res)
        if not responses:
            return _add_cors_headers(HttpResponse(status=202))
        return _add_cors_headers(JsonResponse(responses, safe=False))

    res = _handle_rpc_message(request, payload)
    if res is None:
        return _add_cors_headers(HttpResponse(status=202))
    return _add_cors_headers(JsonResponse(res))
