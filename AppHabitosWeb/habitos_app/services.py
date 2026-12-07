from collections import defaultdict
from datetime import date, datetime, time, timedelta

from django.db import IntegrityError, transaction
from django.db.models import Max, Q, Sum
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from habitos_app.models import Baul, Habito, Historial_habitos, Subtarea, Tag, TagStats, TiposHabitos
from user_app.models import Profile


class ServiceError(Exception):
    """Error controlado de negocio/validación con código HTTP asociado."""

    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


DEFAULT_TIPOS = (
    (1, 'Pomodoro'),
    (2, 'Checker'),
    (3, 'StopWatch'),
)


def ensure_default_tipos_habitos():
    """Garantiza que existan los 3 tipos base si la tabla está vacía o incompleta."""
    existing = set(TiposHabitos.objects.values_list('numero', flat=True))
    for numero, nombre in DEFAULT_TIPOS:
        if numero not in existing:
            TiposHabitos.objects.create(numero=numero, nombre=nombre)
    return TiposHabitos.objects.all().order_by('numero')


def get_local_day_bounds(target_date=None):
    """Retorna (fecha_local, inicio_aware, fin_aware) para el día especificado o hoy."""
    if target_date is None:
        target_date = timezone.localtime(timezone.now()).date()
    inicio_dia = timezone.make_aware(datetime.combine(target_date, time.min))
    fin_dia = timezone.make_aware(datetime.combine(target_date, time.max))
    return target_date, inicio_dia, fin_dia


def parse_int(value, default=None, field_name=None):
    if value is None or value == '':
        return default
    try:
        return int(value)
    except (ValueError, TypeError) as exc:
        if field_name:
            raise ServiceError(f"El campo '{field_name}' debe ser un entero válido.", 400) from exc
        return default


def parse_bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        val = value.strip().lower()
        if val in ('1', 'true', 'yes', 'si', 'sí'):
            return True
        if val in ('0', 'false', 'no'):
            return False
    return default


def parse_iso_datetime(value, field_name):
    if not value or not isinstance(value, str):
        raise ServiceError(f"El campo '{field_name}' es obligatorio en formato ISO 8601.", 400)
    dt = parse_datetime(value)
    if dt is None:
        # Intentar fecha simple YYYY-MM-DD
        d = parse_date(value)
        if d is None:
            raise ServiceError(f"Formato inválido para '{field_name}': {value}", 400)
        dt = datetime.combine(d, time.min)
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    return dt


def parse_date_strict(value, field_name='fecha'):
    if not value or not isinstance(value, str):
        raise ServiceError(f"El campo '{field_name}' es obligatorio (YYYY-MM-DD).", 400)
    d = parse_date(value.strip())
    if d is None:
        raise ServiceError(f"Formato inválido para '{field_name}', se espera YYYY-MM-DD.", 400)
    return d


def preload_habitos_rachas(user, habitos_list):
    """Calcula las rachas de una lista de hábitos en una única consulta SQL."""
    habito_ids = [h.id for h in habitos_list]
    if not habito_ids:
        return {}
    rows = (
        Historial_habitos.objects.filter(fk_habito_id__in=habito_ids)
        .values_list('fk_habito_id', 'fecha_inicio')
        .order_by('-fecha_inicio')
    )
    grouped = defaultdict(list)
    for hid, fecha_inicio in rows:
        grouped[hid].append(fecha_inicio)
    return {h.id: h.racha_dias(fechas_historial=grouped.get(h.id, [])) for h in habitos_list}


def serialize_habitos(user, queryset):
    habitos = list(queryset.select_related('type', 'baul').prefetch_related('tags', 'subtareas'))
    rachas = preload_habitos_rachas(user, habitos)
    return [h.obtener_valores(racha=rachas[h.id]) for h in habitos]


def serialize_historial_item(hist):
    local_inicio = timezone.localtime(hist.fecha_inicio)
    local_fin = timezone.localtime(hist.fecha_fin)
    return {
        'id': hist.id,
        'id_habito': hist.fk_habito_id,
        'habito_nombre': hist.fk_habito.nombre,
        'fecha': local_inicio.strftime('%Y-%m-%d'),
        'fecha_inicio': local_inicio.isoformat(),
        'fecha_fin': local_fin.isoformat(),
        'hora_inicio': local_inicio.strftime('%H:%M:%S'),
        'hora_fin': local_fin.strftime('%H:%M:%S'),
        'duracion_minutos': round(hist.duracion.total_seconds() / 60, 2),
        'duracion_segundos': int(hist.duracion.total_seconds()),
        'duracion_descanso_minutos': round(hist.duracion_descanso.total_seconds() / 60, 2),
    }


def total_minutos_historial_completados_hoy(queryset):
    sum_duracion = queryset.aggregate(total=Sum('duracion'))['total']
    if sum_duracion:
        total_seg = sum_duracion.total_seconds()
        return {
            'Horas': total_seg // 3600,
            'Minutos': (total_seg % 3600) // 60,
            'Segundos': total_seg % 60,
        }
    return {'Horas': 0, 'Minutos': 0, 'Segundos': 0}


def total_minutos_planificados_hoy(habitos):
    total_minutos = sum((h.work_time or 0) * (h.count or 0) for h in habitos)
    return {
        'Horas': total_minutos // 60,
        'Minutos': total_minutos % 60,
    }


def get_today_summary(user):
    """Resumen completo del día para el usuario, optimizado sin consultas N+1."""
    fecha_hoy, inicio_dia, fin_dia = get_local_day_bounds()
    dia_semana = fecha_hoy.isoweekday()

    todos_habitos = list(
        user.listHabitos.select_related('type', 'baul')
        .prefetch_related('tags', 'subtareas')
        .order_by('orden_n', 'id')
    )
    rachas = preload_habitos_rachas(user, todos_habitos)

    # Una sola consulta para saber qué hábitos tienen historial hoy
    historial_hoy_qs = Historial_habitos.objects.filter(
        fk_habito__fk_user=user,
        fecha_inicio__range=(inicio_dia, fin_dia),
    )
    hechos_ids = set(historial_hoy_qs.values_list('fk_habito_id', flat=True))

    no_hechos_hoy = []
    hechos_hoy = []
    archivados = []

    for h in todos_habitos:
        if h.archivado:
            archivados.append(h)
            continue
        if dia_semana in h._get_dias_seleccionados_list():
            if h.id in hechos_ids:
                hechos_hoy.append(h)
            else:
                no_hechos_hoy.append(h)

    return {
        'Habitos_por_hacer': [h.obtener_valores(racha=rachas[h.id]) for h in no_hechos_hoy],
        'Habitos_hechos': [h.obtener_valores(racha=rachas[h.id]) for h in hechos_hoy],
        'Tiempo_Restante_Hoy': total_minutos_planificados_hoy(no_hechos_hoy),
        'Numero_Restante_Hoy': len(no_hechos_hoy),
        'Tiempo_completado_Hoy': total_minutos_historial_completados_hoy(historial_hoy_qs),
        'ListaHArchivados': [h.obtener_valores(racha=rachas[h.id]) for h in archivados],
    }


def list_habitos_filtered(user, archivado='false', favorito=None, tag_id=None, baul_id=None, dia=None, query=None):
    qs = user.listHabitos.all().order_by('orden_n', 'id')
    if archivado == 'true':
        qs = qs.filter(archivado=True)
    elif archivado == 'false':
        qs = qs.filter(archivado=False)
    if favorito is not None:
        qs = qs.filter(es_favorito=parse_bool(favorito))
    if tag_id is not None:
        qs = qs.filter(tags__id=parse_int(tag_id, field_name='tag_id'))
    if baul_id is not None:
        qs = qs.filter(baul_id=parse_int(baul_id, field_name='baul_id'))
    if query:
        qs = qs.filter(Q(nombre__icontains=query) | Q(comentarios__icontains=query))

    habitos_data = serialize_habitos(user, qs.distinct())
    if dia is not None:
        dia_int = parse_int(dia, field_name='dia')
        if not 1 <= dia_int <= 7:
            raise ServiceError("El parámetro 'dia' debe estar entre 1 (Lunes) y 7 (Domingo).", 400)
        habitos_data = [
            h for h in habitos_data
            if str(dia_int) in [d.strip() for d in (h.get('dias_seleccionados') or '').split(',')]
        ]
    return habitos_data


def get_habito_for_user(user, habito_id):
    try:
        return (
            Habito.objects.select_related('type', 'baul')
            .prefetch_related('tags', 'subtareas')
            .get(id=habito_id, fk_user=user)
        )
    except Habito.DoesNotExist as exc:
        raise ServiceError('Hábito no encontrado.', 404) from exc


def get_habito_detail(user, habito_id, historial_limit=20):
    habito = get_habito_for_user(user, habito_id)
    data = habito.obtener_valores()
    historial_qs = habito.listHabitoHistorial.order_by('-fecha_inicio')[:historial_limit]
    data['total_tiempo'] = habito.totalMinutosHabitos()
    data['total_dias'] = habito.cantidadDiasHabito()
    data['historial_reciente'] = [serialize_historial_item(item) for item in historial_qs]
    return data


def _resolve_tipo_habito(type_val):
    ensure_default_tipos_habitos()
    numero = parse_int(type_val, field_name='type')
    try:
        return TiposHabitos.objects.get(numero=numero)
    except TiposHabitos.DoesNotExist as exc:
        raise ServiceError(f"Tipo de hábito '{numero}' no existe. Valores válidos: 1, 2, 3.", 400) from exc


def _resolve_baul_for_user(user, baul_id):
    if baul_id is None or baul_id == '':
        return None
    bid = parse_int(baul_id, field_name='baul')
    try:
        return Baul.objects.get(id=bid, fk_user=user)
    except Baul.DoesNotExist as exc:
        raise ServiceError(f"Baúl '{bid}' no encontrado.", 404) from exc


def _sync_subtareas(habito, subtareas_data):
    if subtareas_data is None:
        return
    if not isinstance(subtareas_data, list):
        raise ServiceError("El campo 'subtareas' debe ser una lista.", 400)

    ids_recibidas = []
    for item in subtareas_data:
        if isinstance(item, dict) and item.get('id'):
            ids_recibidas.append(parse_int(item.get('id'), field_name='subtareas[].id'))

    habito.subtareas.exclude(id__in=ids_recibidas).delete()

    for sub_data in subtareas_data:
        if isinstance(sub_data, str):
            nombre_sub = sub_data.strip()
            sub_id = None
            fecha_comp = None
        elif isinstance(sub_data, dict):
            nombre_sub = (sub_data.get('nombre') or '').strip()
            sub_id = parse_int(sub_data.get('id'))
            fecha_raw = sub_data.get('fecha_completada')
            fecha_comp = parse_date(fecha_raw) if isinstance(fecha_raw, str) and fecha_raw.strip() else None
        else:
            continue

        if not nombre_sub:
            continue

        if sub_id:
            updated = Subtarea.objects.filter(id=sub_id, fk_habito=habito).update(
                nombre=nombre_sub, fecha_completada=fecha_comp
            )
            if not updated:
                Subtarea.objects.create(fk_habito=habito, nombre=nombre_sub, fecha_completada=fecha_comp)
        else:
            Subtarea.objects.create(fk_habito=habito, nombre=nombre_sub, fecha_completada=fecha_comp)


def _validate_dias_seleccionados(dias):
    if dias is None:
        return '1,2,3,4,5,6,7'
    if isinstance(dias, list):
        nums = [parse_int(x, field_name='dias_seleccionados') for x in dias]
    else:
        nums = [int(d.strip()) for d in str(dias).split(',') if d.strip().isdigit()]
    valid = [str(n) for n in nums if 1 <= n <= 7]
    if not valid:
        raise ServiceError("El campo 'dias_seleccionados' debe contener días entre 1 y 7.", 400)
    # Mantener orden único
    dedup = list(dict.fromkeys(valid))
    return ','.join(dedup)


@transaction.atomic
def create_or_update_habito(user, data, habito_id=None, partial=False):
    if not isinstance(data, dict):
        raise ServiceError('El cuerpo JSON debe ser un objeto.', 400)

    is_update = habito_id is not None
    habito = get_habito_for_user(user, habito_id) if is_update else None

    if not is_update:
        nombre = (data.get('nombre') or '').strip()
        if not nombre:
            raise ServiceError("El campo 'nombre' es obligatorio.", 400)

        type_raw = data.get('type', data.get('type__numero', 2))
        tipo_obj = _resolve_tipo_habito(type_raw)

        work_time = parse_int(data.get('work_time'), default=25 if tipo_obj.numero == 1 else 0, field_name='work_time')
        short_break = parse_int(data.get('short_break'), default=5 if tipo_obj.numero == 1 else 0, field_name='short_break')
        count = parse_int(data.get('count'), default=1, field_name='count')
        orden_n = parse_int(data.get('orden_n'), default=None, field_name='orden_n')
        if orden_n is None:
            max_orden = Habito.objects.filter(fk_user=user).aggregate(m=Max('orden_n'))['m']
            orden_n = 1 if max_orden is None else max_orden + 1

        max_num = Habito.objects.aggregate(m=Max('numero'))['m']
        nuevo_numero = 1 if max_num is None else max_num + 1

        baul_raw = data.get('baul') if 'baul' in data else data.get('baul_id')
        baul_obj = _resolve_baul_for_user(user, baul_raw)

        habito = Habito.objects.create(
            numero=nuevo_numero,
            nombre=nombre,
            comentarios=data.get('comentarios') or '',
            work_time=work_time,
            short_break=short_break,
            count=count,
            type=tipo_obj,
            orden_n=orden_n,
            color=(data.get('color') or 'FFFFFF')[:7],
            archivado=parse_bool(data.get('archivado'), default=False),
            baul=baul_obj,
            objetivo=parse_int(data.get('objetivo'), default=0, field_name='objetivo'),
            progresion=parse_int(data.get('progresion'), default=0, field_name='progresion'),
            dias_seleccionados=_validate_dias_seleccionados(data.get('dias_seleccionados')),
            hora_inicio=(data.get('hora_inicio') or None),
            hora_limite=(data.get('hora_limite') or None),
            es_favorito=parse_bool(data.get('es_favorito'), default=False),
            reminder_hora=parse_int(data.get('reminder_hora'), default=None, field_name='reminder_hora'),
            reminder_minuto=parse_int(data.get('reminder_minuto'), default=None, field_name='reminder_minuto'),
            reminder_enabled=parse_bool(data.get('reminder_enabled'), default=False),
            checker_time=parse_int(data.get('checker_time'), default=0, field_name='checker_time'),
            fk_user=user,
        )
    else:
        if 'nombre' in data:
            nombre = (data.get('nombre') or '').strip()
            if not nombre:
                raise ServiceError("El campo 'nombre' no puede estar vacío.", 400)
            habito.nombre = nombre
        elif not partial:
            raise ServiceError("El campo 'nombre' es obligatorio.", 400)

        if 'comentarios' in data:
            habito.comentarios = data.get('comentarios') or ''
        if 'work_time' in data:
            habito.work_time = parse_int(data.get('work_time'), default=habito.work_time, field_name='work_time')
        if 'short_break' in data:
            habito.short_break = parse_int(data.get('short_break'), default=habito.short_break, field_name='short_break')
        if 'count' in data:
            habito.count = parse_int(data.get('count'), default=habito.count, field_name='count')
        if 'type' in data or 'type__numero' in data:
            type_raw = data.get('type', data.get('type__numero'))
            habito.type = _resolve_tipo_habito(type_raw)
        if 'orden_n' in data and data.get('orden_n') is not None:
            habito.orden_n = parse_int(data.get('orden_n'), default=habito.orden_n, field_name='orden_n')
        if 'color' in data and data.get('color') is not None:
            habito.color = str(data.get('color'))[:7]
        if 'archivado' in data and data.get('archivado') is not None:
            habito.archivado = parse_bool(data.get('archivado'), default=habito.archivado)
        if 'objetivo' in data and data.get('objetivo') is not None:
            habito.objetivo = parse_int(data.get('objetivo'), default=habito.objetivo, field_name='objetivo')
        if 'progresion' in data and data.get('progresion') is not None:
            habito.progresion = parse_int(data.get('progresion'), default=habito.progresion, field_name='progresion')
        if 'dias_seleccionados' in data and data.get('dias_seleccionados') is not None:
            habito.dias_seleccionados = _validate_dias_seleccionados(data.get('dias_seleccionados'))
        if 'hora_inicio' in data:
            habito.hora_inicio = data.get('hora_inicio') or None
        if 'hora_limite' in data:
            habito.hora_limite = data.get('hora_limite') or None
        if 'es_favorito' in data:
            habito.es_favorito = parse_bool(data.get('es_favorito'), default=habito.es_favorito)
        if 'reminder_hora' in data:
            habito.reminder_hora = parse_int(data.get('reminder_hora'), default=None, field_name='reminder_hora')
        if 'reminder_minuto' in data:
            habito.reminder_minuto = parse_int(data.get('reminder_minuto'), default=None, field_name='reminder_minuto')
        if 'reminder_enabled' in data:
            habito.reminder_enabled = parse_bool(data.get('reminder_enabled'), default=habito.reminder_enabled)
        if 'checker_time' in data and data.get('checker_time') is not None:
            habito.checker_time = parse_int(data.get('checker_time'), default=0, field_name='checker_time')
        if 'baul' in data or 'baul_id' in data:
            baul_raw = data.get('baul') if 'baul' in data else data.get('baul_id')
            habito.baul = _resolve_baul_for_user(user, baul_raw)

        habito.save()

    if 'tags' in data:
        tag_ids = data.get('tags') or []
        if not isinstance(tag_ids, list):
            raise ServiceError("El campo 'tags' debe ser una lista de IDs.", 400)
        clean_tag_ids = [parse_int(tid, field_name='tags[]') for tid in tag_ids]
        tags = Tag.objects.filter(id__in=clean_tag_ids, fk_user=user)
        habito.tags.set(tags)

    if 'subtareas' in data:
        _sync_subtareas(habito, data.get('subtareas'))

    habito.refresh_from_db()
    return habito


def delete_habito_for_user(user, habito_id):
    habito = get_habito_for_user(user, habito_id)
    habito.delete()


def archive_habito_for_user(user, habito_id, archivado=None, baul_id=None):
    habito = get_habito_for_user(user, habito_id)
    nuevo_estado = (not habito.archivado) if archivado is None else parse_bool(archivado)
    habito.archivado = nuevo_estado
    if habito.archivado:
        if baul_id is not None:
            habito.baul = _resolve_baul_for_user(user, baul_id)
        else:
            default_baul, _ = Baul.objects.get_or_create(
                nombre='General', fk_user=user, defaults={'color': '#FFFFFF'}
            )
            habito.baul = default_baul
    else:
        habito.baul = None
    habito.save()
    return habito


def reorder_habitos_for_user(user, habitos_ids):
    if not isinstance(habitos_ids, list):
        raise ServiceError('Se espera una lista de IDs de hábitos.', 400)
    clean_ids = [parse_int(i, field_name='habitos_ids[]') for i in habitos_ids]
    habitos = Habito.objects.filter(fk_user=user, id__in=clean_ids)
    habitos_dict = {h.id: h for h in habitos}
    habitos_ordenados = [habitos_dict[hid] for hid in clean_ids if hid in habitos_dict]
    for idx, habito in enumerate(habitos_ordenados):
        habito.orden_n = idx
    if habitos_ordenados:
        Habito.objects.bulk_update(habitos_ordenados, ['orden_n'])
    return len(habitos_ordenados)


def toggle_subtarea_for_user(user, subtarea_id):
    try:
        subtarea = Subtarea.objects.get(id=subtarea_id, fk_habito__fk_user=user)
    except Subtarea.DoesNotExist as exc:
        raise ServiceError('Subtarea no encontrada.', 404) from exc

    fecha_actual_local = timezone.localtime(timezone.now()).date()
    if subtarea.fecha_completada == fecha_actual_local:
        subtarea.fecha_completada = None
        completada = False
    else:
        subtarea.fecha_completada = fecha_actual_local
        completada = True
    subtarea.save()
    return {
        'status': 'success',
        'mensaje': 'Subtarea modificada correctamente',
        'subtarea_id': subtarea.id,
        'completada': completada,
        'fecha_completada': subtarea.fecha_completada.strftime('%Y-%m-%d') if subtarea.fecha_completada else None,
    }


def actualizar_estadisticas_tag(habito, delta_duracion, fecha):
    """Actualiza TagStats sumando o restando un timedelta, evitando valores negativos."""
    if not delta_duracion:
        return
    for tag in habito.tags.all():
        tag_stat, _ = TagStats.objects.get_or_create(
            tag=tag,
            fecha=fecha,
            defaults={'tiempo_total': timedelta(0)},
        )
        nuevo_total = tag_stat.tiempo_total + delta_duracion
        if nuevo_total < timedelta(0):
            nuevo_total = timedelta(0)
        tag_stat.tiempo_total = nuevo_total
        tag_stat.save()


@transaction.atomic
def complete_habito_for_user(
    user,
    habito_id,
    fecha_inicio_str=None,
    fecha_fin_str=None,
    duracion_minutos=None,
    duracion_descanso_minutos=0,
):
    habito = get_habito_for_user(user, habito_id)
    now = timezone.now()

    if fecha_inicio_str and fecha_fin_str:
        fecha_inicio = parse_iso_datetime(fecha_inicio_str, 'fecha_inicio')
        fecha_fin = parse_iso_datetime(fecha_fin_str, 'fecha_fin')
        if fecha_fin < fecha_inicio:
            raise ServiceError("'fecha_fin' no puede ser anterior a 'fecha_inicio'.", 400)
        duracion = fecha_fin - fecha_inicio
    else:
        if duracion_minutos is not None:
            mins = float(duracion_minutos)
            if mins < 0:
                raise ServiceError("'duracion_minutos' no puede ser negativo.", 400)
            duracion = timedelta(minutes=mins)
        elif habito.work_time and habito.count:
            duracion = timedelta(minutes=habito.work_time * habito.count)
        elif habito.checker_time:
            duracion = timedelta(minutes=habito.checker_time)
        else:
            duracion = timedelta(0)

        if fecha_inicio_str:
            fecha_inicio = parse_iso_datetime(fecha_inicio_str, 'fecha_inicio')
            fecha_fin = fecha_inicio + duracion
        else:
            fecha_fin = now
            fecha_inicio = fecha_fin - duracion

    descanso_mins = float(duracion_descanso_minutos or 0)
    if descanso_mins < 0:
        raise ServiceError("'duracion_descanso' no puede ser negativo.", 400)
    duracion_descanso = timedelta(minutes=descanso_mins)

    historial = Historial_habitos.objects.create(
        fk_habito=habito,
        fecha_inicio=fecha_inicio,
        fecha_fin=fecha_fin,
        duracion=duracion,
        duracion_descanso=duracion_descanso,
    )
    fecha_local = timezone.localtime(fecha_inicio).date()
    actualizar_estadisticas_tag(habito, duracion, fecha_local)
    return historial


def get_habito_historial_for_user(user, habito_id, fecha_inicio=None, fecha_fin=None, limit=100):
    habito = get_habito_for_user(user, habito_id)
    qs = habito.listHabitoHistorial.select_related('fk_habito').order_by('-fecha_inicio')
    if fecha_inicio:
        d_ini = parse_date_strict(fecha_inicio, 'fecha_inicio')
        _, ini_aware, _ = get_local_day_bounds(d_ini)
        qs = qs.filter(fecha_inicio__gte=ini_aware)
    if fecha_fin:
        d_fin = parse_date_strict(fecha_fin, 'fecha_fin')
        _, _, fin_aware = get_local_day_bounds(d_fin)
        qs = qs.filter(fecha_inicio__lte=fin_aware)

    limit_int = max(1, min(parse_int(limit, default=100, field_name='limit'), 500))
    items = list(qs[:limit_int])
    return {
        'habito': habito.obtener_valores(),
        'total_tiempo': habito.totalMinutosHabitos(),
        'total_dias': habito.cantidadDiasHabito(),
        'total_registros': qs.count(),
        'historial': [serialize_historial_item(item) for item in items],
    }


def get_global_historial_for_user(user, fecha_inicio=None, fecha_fin=None, habito_id=None, tag_id=None, limit=100):
    qs = Historial_habitos.objects.filter(fk_habito__fk_user=user).select_related('fk_habito').order_by('-fecha_inicio')
    if habito_id is not None:
        qs = qs.filter(fk_habito_id=parse_int(habito_id, field_name='habito_id'))
    if tag_id is not None:
        qs = qs.filter(fk_habito__tags__id=parse_int(tag_id, field_name='tag_id')).distinct()
    if fecha_inicio:
        d_ini = parse_date_strict(fecha_inicio, 'fecha_inicio')
        _, ini_aware, _ = get_local_day_bounds(d_ini)
        qs = qs.filter(fecha_inicio__gte=ini_aware)
    if fecha_fin:
        d_fin = parse_date_strict(fecha_fin, 'fecha_fin')
        _, _, fin_aware = get_local_day_bounds(d_fin)
        qs = qs.filter(fecha_inicio__lte=fin_aware)

    limit_int = max(1, min(parse_int(limit, default=100, field_name='limit'), 500))
    total_registros = qs.count()
    total_dur = qs.aggregate(total=Sum('duracion'))['total'] or timedelta(0)
    total_seg = total_dur.total_seconds()
    items = list(qs[:limit_int])
    return {
        'total_registros': total_registros,
        'total_tiempo': {
            'Horas': int(total_seg // 3600),
            'Minutos': int((total_seg % 3600) // 60),
            'Segundos': int(total_seg % 60),
        },
        'historial': [serialize_historial_item(item) for item in items],
    }


@transaction.atomic
def edit_historial_duration_for_user(user, habito_id, fecha_str, horas=0, minutos=0, segundos=0):
    habito = get_habito_for_user(user, habito_id)
    fecha_obj = parse_date_strict(fecha_str, 'fecha')
    h = parse_int(horas, default=0, field_name='horas')
    m = parse_int(minutos, default=0, field_name='minutos')
    s = parse_int(segundos, default=0, field_name='segundos')
    if h < 0 or m < 0 or s < 0:
        raise ServiceError('La duración no puede tener valores negativos.', 400)

    nueva_duracion = timedelta(hours=h, minutes=m, seconds=s)
    _, ini_dia, fin_dia = get_local_day_bounds(fecha_obj)
    qs = Historial_habitos.objects.filter(fk_habito=habito, fecha_inicio__range=(ini_dia, fin_dia))
    if qs.exists():
        registro = qs.first()
        delta = nueva_duracion - registro.duracion
        registro.duracion = nueva_duracion
        registro.save()
    else:
        registro = Historial_habitos.objects.create(
            fk_habito=habito,
            fecha_inicio=ini_dia,
            fecha_fin=ini_dia,
            duracion=nueva_duracion,
            duracion_descanso=timedelta(0),
        )
        delta = nueva_duracion

    actualizar_estadisticas_tag(habito, delta, fecha_obj)
    return habito, registro


@transaction.atomic
def delete_historial_for_user(user, historial_id):
    try:
        registro = Historial_habitos.objects.select_related('fk_habito').get(
            id=historial_id, fk_habito__fk_user=user
        )
    except Historial_habitos.DoesNotExist as exc:
        raise ServiceError('Registro de historial no encontrado.', 404) from exc

    fecha_local = timezone.localtime(registro.fecha_inicio).date()
    actualizar_estadisticas_tag(registro.fk_habito, -registro.duracion, fecha_local)
    registro.delete()


# ---- Tags ----

def list_tags_for_user(user):
    return [t.obtener_valores() for t in Tag.objects.filter(fk_user=user).order_by('nombre')]


def create_tag_for_user(user, nombre, descripcion='', color='#CCCCCC'):
    clean_name = (nombre or '').strip()
    if not clean_name:
        raise ServiceError("El nombre del tag es obligatorio.", 400)
    try:
        tag = Tag.objects.create(
            nombre=clean_name,
            descripcion=descripcion or '',
            color=(color or '#CCCCCC')[:7],
            fk_user=user,
        )
    except IntegrityError as exc:
        raise ServiceError(f"Ya existe un tag con el nombre '{clean_name}'.", 409) from exc
    return tag.obtener_valores()


def update_tag_for_user(user, tag_id, nombre=None, descripcion=None, color=None):
    try:
        tag = Tag.objects.get(id=tag_id, fk_user=user)
    except Tag.DoesNotExist as exc:
        raise ServiceError('Tag no encontrado.', 404) from exc

    if nombre is not None:
        clean_name = nombre.strip()
        if not clean_name:
            raise ServiceError("El nombre del tag no puede estar vacío.", 400)
        tag.nombre = clean_name
    if descripcion is not None:
        tag.descripcion = descripcion
    if color is not None:
        tag.color = color[:7]
    try:
        tag.save()
    except IntegrityError as exc:
        raise ServiceError(f"Ya existe un tag con el nombre '{tag.nombre}'.", 409) from exc
    return tag.obtener_valores()


def delete_tag_for_user(user, tag_id):
    try:
        tag = Tag.objects.get(id=tag_id, fk_user=user)
    except Tag.DoesNotExist as exc:
        raise ServiceError('Tag no encontrado.', 404) from exc
    tag.delete()


# ---- Baúles ----

def list_baules_for_user(user):
    baules = Baul.objects.filter(fk_user=user).order_by('id')
    if not baules.exists():
        default_baul = Baul.objects.create(nombre='General', color='#FFFFFF', fk_user=user)
        user.listHabitos.filter(archivado=True, baul__isnull=True).update(baul=default_baul)
        baules = Baul.objects.filter(fk_user=user).order_by('id')
    return [{'id': b.id, 'nombre': b.nombre, 'color': b.color} for b in baules]


def create_baul_for_user(user, nombre, color='#FFFFFF'):
    clean_name = (nombre or '').strip()
    if not clean_name:
        raise ServiceError("El nombre del baúl es obligatorio.", 400)
    baul = Baul.objects.create(nombre=clean_name, color=(color or '#FFFFFF')[:7], fk_user=user)
    return {'id': baul.id, 'nombre': baul.nombre, 'color': baul.color}


def update_baul_for_user(user, baul_id, nombre=None, color=None):
    try:
        baul = Baul.objects.get(id=baul_id, fk_user=user)
    except Baul.DoesNotExist as exc:
        raise ServiceError('Baúl no encontrado.', 404) from exc
    if nombre is not None:
        clean_name = nombre.strip()
        if not clean_name:
            raise ServiceError("El nombre del baúl no puede estar vacío.", 400)
        baul.nombre = clean_name
    if color is not None:
        baul.color = color[:7]
    baul.save()
    return {'id': baul.id, 'nombre': baul.nombre, 'color': baul.color}


def delete_baul_for_user(user, baul_id):
    try:
        baul = Baul.objects.get(id=baul_id, fk_user=user)
    except Baul.DoesNotExist as exc:
        raise ServiceError('Baúl no encontrado.', 404) from exc
    baul.delete()


# ---- User Config ----

def _format_hhmm(val):
    if isinstance(val, str):
        return val[:5]
    return val.strftime('%H:%M')


def get_user_config_data(user):
    profile, _ = Profile.objects.get_or_create(user=user)
    return {
        'inicio_dia': _format_hhmm(profile.inicio_dia),
        'fin_dia': _format_hhmm(profile.fin_dia),
        'username': user.username,
    }


def _parse_hhmm(value, field_name):
    if not isinstance(value, str):
        raise ServiceError(f"El campo '{field_name}' debe tener formato HH:MM.", 400)
    try:
        return datetime.strptime(value.strip(), '%H:%M').time()
    except ValueError as exc:
        raise ServiceError(f"Formato inválido para '{field_name}', se espera HH:MM.", 400) from exc


def update_user_config_data(user, inicio_dia=None, fin_dia=None):
    profile, _ = Profile.objects.get_or_create(user=user)
    if inicio_dia is not None:
        profile.inicio_dia = _parse_hhmm(inicio_dia, 'inicio_dia')
    if fin_dia is not None:
        profile.fin_dia = _parse_hhmm(fin_dia, 'fin_dia')
    profile.save()
    return get_user_config_data(user)


# ---- Estadísticas optimizadas y reales ----

def _filter_historial_for_stats(usuario, fecha_inicio, fecha_fin, tag_id=None):
    qs = Historial_habitos.objects.filter(fk_habito__fk_user=usuario)
    if tag_id:
        qs = qs.filter(fk_habito__tags__id=tag_id).distinct()
    if fecha_inicio:
        _, ini_aware, _ = get_local_day_bounds(fecha_inicio)
        _, _, fin_aware = get_local_day_bounds(fecha_fin)
        qs = qs.filter(fecha_inicio__range=(ini_aware, fin_aware))
    return qs


def calcular_resumen_tags(usuario, fecha_inicio, fecha_fin, tag_id=None):
    historial_qs = _filter_historial_for_stats(usuario, fecha_inicio, fecha_fin, tag_id)
    registros = list(
        historial_qs.values_list('fk_habito_id', 'fecha_inicio', 'duracion')
    )

    total_segundos = sum(d.total_seconds() for _, _, d in registros)
    horas_total = int(total_segundos // 3600)
    minutos_total = int((total_segundos % 3600) // 60)

    # Tiempo por hábito y día en memoria (0 queries adicionales)
    tiempo_por_habito = defaultdict(float)
    tiempo_por_dia = defaultdict(float)
    for hid, f_ini, dur in registros:
        seg = dur.total_seconds()
        tiempo_por_habito[hid] += seg
        local_d = timezone.localtime(f_ini).date()
        tiempo_por_dia[local_d] += seg

    # Mapear hábitos a tags en 1 sola query
    tags_qs = Tag.objects.filter(fk_user=usuario).prefetch_related('habitos')
    if tag_id:
        tags_qs = tags_qs.filter(id=tag_id)
    tag_totales = {}
    for tag in tags_qs:
        total_tag = sum(tiempo_por_habito.get(h.id, 0.0) for h in tag.habitos.all() if h.fk_user_id == usuario.id)
        if total_tag > 0:
            tag_totales[tag.nombre] = total_tag

    tag_mas_activo = max(tag_totales, key=tag_totales.get) if tag_totales else '-'
    dia_mas_productivo = max(tiempo_por_dia, key=tiempo_por_dia.get) if tiempo_por_dia else None

    if fecha_inicio:
        dias_totales = max(1, (fecha_fin - fecha_inicio).days + 1)
    elif tiempo_por_dia:
        dias_totales = max(1, (fecha_fin - min(tiempo_por_dia.keys())).days + 1)
    else:
        dias_totales = 1

    promedio_seg_dia = total_segundos / dias_totales
    return {
        'tiempoTotal': {'horas': horas_total, 'minutos': minutos_total},
        'tagMasActivo': tag_mas_activo,
        'diaMasProductivo': dia_mas_productivo.isoformat() if dia_mas_productivo else None,
        'promedioDiario': {
            'horas': int(promedio_seg_dia // 3600),
            'minutos': int((promedio_seg_dia % 3600) // 60),
        },
    }


def calcular_distribucion_tags(usuario, fecha_inicio, fecha_fin, tag_id=None):
    tags_qs = Tag.objects.filter(fk_user=usuario).prefetch_related('habitos')
    if tag_id:
        tags_qs = tags_qs.filter(id=tag_id)
    tags = list(tags_qs)
    if not tags:
        return []

    historial_qs = _filter_historial_for_stats(usuario, fecha_inicio, fecha_fin, tag_id)
    registros = list(historial_qs.values_list('fk_habito_id', 'fecha_inicio', 'duracion'))

    habito_registros = defaultdict(list)
    for hid, f_ini, dur in registros:
        habito_registros[hid].append((timezone.localtime(f_ini).date(), dur.total_seconds()))

    # Punto medio para calcular tendencia real
    if fecha_inicio:
        mitad = fecha_inicio + timedelta(days=max(1, (fecha_fin - fecha_inicio).days // 2))
    else:
        mitad = fecha_fin - timedelta(days=15)

    distribucion = []
    for tag in tags:
        h_ids = [h.id for h in tag.habitos.all() if h.fk_user_id == usuario.id]
        sesiones = 0
        seg_total = 0.0
        seg_primera_mitad = 0.0
        seg_segunda_mitad = 0.0
        ultimo_uso = None

        for hid in h_ids:
            for local_d, seg in habito_registros.get(hid, []):
                sesiones += 1
                seg_total += seg
                if ultimo_uso is None or local_d > ultimo_uso:
                    ultimo_uso = local_d
                if local_d >= mitad:
                    seg_segunda_mitad += seg
                else:
                    seg_primera_mitad += seg

        if sesiones == 0:
            continue

        if seg_primera_mitad == 0 and seg_segunda_mitad > 0:
            tendencia = 'Subiendo'
        elif seg_primera_mitad > 0:
            ratio = (seg_segunda_mitad - seg_primera_mitad) / seg_primera_mitad
            if ratio > 0.1:
                tendencia = 'Subiendo'
            elif ratio < -0.1:
                tendencia = 'Bajando'
            else:
                tendencia = 'Estable'
        else:
            tendencia = 'Estable'

        minutos_total = int(seg_total / 60)
        distribucion.append({
            'tag': tag.nombre,
            'tiempo': minutos_total,
            'color': tag.color,
            'sesiones': sesiones,
            'promedioSesion': round(minutos_total / sesiones, 1),
            'ultimoUso': ultimo_uso.isoformat() if ultimo_uso else None,
            'tendencia': tendencia,
        })

    return sorted(distribucion, key=lambda x: x['tiempo'], reverse=True)


def calcular_tendencia_temporal(usuario, fecha_inicio, fecha_fin, tag_id=None):
    if not fecha_inicio:
        fecha_inicio = fecha_fin - timedelta(days=30)

    fechas = []
    cursor = fecha_inicio
    while cursor <= fecha_fin:
        fechas.append(cursor)
        cursor += timedelta(days=1)
    fechas_iso = [f.isoformat() for f in fechas]

    tags_qs = Tag.objects.filter(fk_user=usuario).prefetch_related('habitos')
    if tag_id:
        tags_qs = tags_qs.filter(id=tag_id)
    tags = list(tags_qs[:5])

    _, ini_aware, _ = get_local_day_bounds(fecha_inicio)
    _, _, fin_aware = get_local_day_bounds(fecha_fin)
    registros = list(
        Historial_habitos.objects.filter(
            fk_habito__fk_user=usuario,
            fecha_inicio__range=(ini_aware, fin_aware),
        ).values_list('fk_habito_id', 'fecha_inicio', 'duracion')
    )

    habito_fecha_seg = defaultdict(float)
    for hid, f_ini, dur in registros:
        local_d = timezone.localtime(f_ini).date()
        habito_fecha_seg[(hid, local_d)] += dur.total_seconds()

    datasets = []
    for tag in tags:
        h_ids = [h.id for h in tag.habitos.all() if h.fk_user_id == usuario.id]
        data = []
        for d in fechas:
            total_seg = sum(habito_fecha_seg.get((hid, d), 0.0) for hid in h_ids)
            data.append(int(total_seg / 60))
        datasets.append({
            'label': tag.nombre,
            'data': data,
            'backgroundColor': tag.color,
            'borderColor': tag.color,
        })

    return {'labels': fechas_iso, 'datasets': datasets}


def calcular_comparacion_diaria(usuario, fecha_inicio, fecha_fin, tag_id=None):
    dias_semana = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']
    historial_qs = _filter_historial_for_stats(usuario, fecha_inicio, fecha_fin, tag_id)
    registros = list(historial_qs.values_list('fecha_inicio', 'duracion'))

    buckets = [[] for _ in range(7)]
    for f_ini, dur in registros:
        weekday_idx = timezone.localtime(f_ini).isoweekday() - 1  # 0=Lunes .. 6=Domingo
        buckets[weekday_idx].append(dur.total_seconds() / 60)

    data_dias = [int(sum(b) / len(b)) if b else 0 for b in buckets]
    return {
        'labels': dias_semana,
        'datasets': [{
            'label': 'Tiempo promedio (minutos)',
            'data': data_dias,
            'backgroundColor': 'rgba(59, 130, 246, 0.8)',
        }],
    }


def calcular_regularidad(usuario, fecha_inicio, fecha_fin, tag_id=None):
    """Calcula la regularidad real de los hábitos del usuario en el período."""
    if not fecha_inicio:
        fecha_inicio = fecha_fin - timedelta(days=30)

    habitos_qs = Habito.objects.filter(fk_user=usuario, archivado=False)
    if tag_id:
        habitos_qs = habitos_qs.filter(tags__id=tag_id).distinct()
    habitos = list(habitos_qs)

    buckets = [0, 0, 0, 0]  # Muy Regular, Regular, Irregular, Muy Irregular
    if habitos:
        _, ini_aware, _ = get_local_day_bounds(fecha_inicio)
        _, _, fin_aware = get_local_day_bounds(fecha_fin)
        registros = Historial_habitos.objects.filter(
            fk_habito__in=habitos,
            fecha_inicio__range=(ini_aware, fin_aware),
        ).values_list('fk_habito_id', 'fecha_inicio')

        fechas_por_habito = defaultdict(set)
        for hid, f_ini in registros:
            fechas_por_habito[hid].add(timezone.localtime(f_ini).date())

        # Contar días de la semana en el rango una sola vez
        conteo_weekdays = defaultdict(int)
        cursor = fecha_inicio
        while cursor <= fecha_fin:
            conteo_weekdays[cursor.isoweekday()] += 1
            cursor += timedelta(days=1)

        for habito in habitos:
            dias_sel = habito._get_dias_seleccionados_list()
            dias_programados = sum(conteo_weekdays[d] for d in dias_sel)
            if dias_programados <= 0:
                continue
            cumplidos = len(fechas_por_habito.get(habito.id, set()))
            tasa = (cumplidos / dias_programados) * 100
            if tasa >= 80:
                buckets[0] += 1
            elif tasa >= 50:
                buckets[1] += 1
            elif tasa >= 20:
                buckets[2] += 1
            else:
                buckets[3] += 1

    return {
        'labels': ['Muy Regular', 'Regular', 'Irregular', 'Muy Irregular'],
        'data': buckets,
        'backgroundColor': ['#10B981', '#F59E0B', '#EF4444', '#6B7280'],
    }


def get_statistics_for_user(user, periodo=30, tag_id=None):
    fecha_fin = timezone.localtime(timezone.now()).date()
    if str(periodo) == 'all':
        fecha_inicio = None
    else:
        dias = parse_int(periodo, default=30, field_name='periodo')
        if dias <= 0:
            raise ServiceError("El parámetro 'periodo' debe ser un número positivo o 'all'.", 400)
        fecha_inicio = fecha_fin - timedelta(days=dias)

    clean_tag_id = parse_int(tag_id, default=None, field_name='tag') if tag_id else None

    return {
        'resumen': calcular_resumen_tags(user, fecha_inicio, fecha_fin, clean_tag_id),
        'distribucionTags': calcular_distribucion_tags(user, fecha_inicio, fecha_fin, clean_tag_id),
        'tendenciaTemporal': calcular_tendencia_temporal(user, fecha_inicio, fecha_fin, clean_tag_id),
        'comparacionDiaria': calcular_comparacion_diaria(user, fecha_inicio, fecha_fin, clean_tag_id),
        'regularidad': calcular_regularidad(user, fecha_inicio, fecha_fin, clean_tag_id),
        'success': True,
    }
