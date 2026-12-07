import csv
import json
from datetime import datetime, timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from user_app.auth import api_login_required

from .models import Baul, Habito, Historial_habitos, Tag, TiposHabitos
from .services import (
    ServiceError,
    actualizar_estadisticas_tag,
    archive_habito_for_user,
    calcular_comparacion_diaria,
    calcular_distribucion_tags,
    calcular_regularidad,
    calcular_resumen_tags,
    calcular_tendencia_temporal,
    create_baul_for_user,
    create_or_update_habito,
    create_tag_for_user,
    delete_baul_for_user,
    delete_habito_for_user,
    delete_tag_for_user,
    edit_historial_duration_for_user,
    get_habito_for_user,
    get_local_day_bounds,
    get_statistics_for_user,
    get_today_summary,
    list_baules_for_user,
    list_tags_for_user,
    parse_int,
    reorder_habitos_for_user,
    serialize_habitos,
    toggle_subtarea_for_user,
    update_baul_for_user,
    update_tag_for_user,
)


def _parse_json_body(request):
    try:
        return json.loads(request.body or b'{}')
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ServiceError('Cuerpo JSON inválido.', 400) from exc


def totalMinutosHistorialCompletadosHoy(lista):
    sumlistaHistorialHab = lista.aggregate(Sum('duracion'))['duracion__sum']
    if sumlistaHistorialHab:
        duracion_total_segundos = sumlistaHistorialHab.total_seconds()
        horas = duracion_total_segundos // 3600
        minutos = (duracion_total_segundos % 3600) // 60
        segundos = duracion_total_segundos % 60
        return {'Horas': horas, 'Minutos': minutos, 'Segundos': segundos}
    return {'Horas': 0, 'Minutos': 0, 'Segundos': 0}


def totalMinutosHistorialHoy(listaHoy):
    total_minutos = sum(habito.work_time * habito.count for habito in listaHoy)
    return {'Horas': total_minutos // 60, 'Minutos': total_minutos % 60}


def listar_habitos(Usuario):
    return get_today_summary(Usuario)


@api_login_required
def obtener_habitos_restantes_hoy(request):
    context = get_today_summary(request.user)
    return JsonResponse(context, safe=False)


@login_required
def home_habitos(request):
    return render(request, 'habitos_app/habitos_home.html', {})


@api_login_required
def check_habito(request, habito):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        datos = _parse_json_body(request)
        habito_obj = get_habito_for_user(request.user, parse_int(habito, field_name='habito'))

        fecha_inicio_raw = datos.get('fechaInicio')
        fecha_fin_raw = datos.get('fechaFin')
        fecha_inicio = parse_datetime(fecha_inicio_raw) if fecha_inicio_raw else None
        fecha_fin = parse_datetime(fecha_fin_raw) if fecha_fin_raw else None
        if not fecha_inicio or not fecha_fin:
            return JsonResponse({'error': 'fechaInicio y fechaFin válidas son obligatorias'}, status=400)

        if timezone.is_naive(fecha_inicio):
            fecha_inicio = timezone.make_aware(fecha_inicio)
        if timezone.is_naive(fecha_fin):
            fecha_fin = timezone.make_aware(fecha_fin)
        if fecha_fin < fecha_inicio:
            return JsonResponse({'error': 'fechaFin no puede ser anterior a fechaInicio'}, status=400)

        duracion = fecha_fin - fecha_inicio
        duracion_descanso = timedelta(minutes=float(datos.get('duracionDescanso', 0) or 0))

        Historial_habitos.objects.create(
            fk_habito=habito_obj,
            fecha_inicio=fecha_inicio,
            fecha_fin=fecha_fin,
            duracion=duracion,
            duracion_descanso=duracion_descanso,
        )

        fecha_local = timezone.localtime(fecha_inicio).date()
        actualizar_estadisticas_tag(habito_obj, duracion, fecha_local)
        return JsonResponse({'mensaje': 'Datos recibidos correctamente'})
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)
    except (ValueError, TypeError) as exc:
        return JsonResponse({'error': str(exc)}, status=400)


@api_login_required
def getHabitosOnly(request):
    listaHabitos = list(request.user.listHabitos.all().values())
    return JsonResponse({'listaHabitos': listaHabitos}, safe=False)


@api_login_required
def getHistorialHabito(request, id_habito):
    try:
        habito_obj = get_habito_for_user(request.user, parse_int(id_habito, field_name='id_habito'))
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)

    objetoHistorialHabito = list(
        Historial_habitos.objects.filter(fk_habito=habito_obj).select_related('fk_habito')
    )
    if objetoHistorialHabito:
        lista_HistorialHabito = [h.obtenerHistorialFormateado() for h in objetoHistorialHabito]
        lista_HistorialFechaDuracion = [h.obtenerHistorialFechaDuracion() for h in objetoHistorialHabito]
        varTotalTimpoHabito = habito_obj.totalMinutosHabitos()
        varTotalDiasHabito = habito_obj.cantidadDiasHabito()
    else:
        lista_HistorialHabito = []
        lista_HistorialFechaDuracion = []
        varTotalTimpoHabito = {'Horas': 0, 'Minutos': 0, 'Segundos': 0}
        varTotalDiasHabito = 0

    return JsonResponse(
        {
            'lista_HistorialHabito': lista_HistorialHabito,
            'data_historial': lista_HistorialFechaDuracion,
            'TotalTiempo': varTotalTimpoHabito,
            'TotalDias': varTotalDiasHabito,
        },
        safe=False,
    )


@api_login_required
def getHistorialHabitosBar(request, id_habito):
    try:
        habito_obj = get_habito_for_user(request.user, parse_int(id_habito, field_name='id_habito'))
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)

    objetoHistorialHabito = list(
        Historial_habitos.objects.filter(fk_habito=habito_obj).select_related('fk_habito')
    )
    return JsonResponse(
        {
            'lista_HistorialHabito': [h.obtenerHistorialFormateado() for h in objetoHistorialHabito],
            'data_historial': [h.obtenerHistorialFechaDuracion() for h in objetoHistorialHabito],
        },
        safe=False,
    )


@api_login_required
def guardar_habito(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'error': 'Se espera una solicitud POST'}, status=405)
    try:
        data = _parse_json_body(request)
        habito_id = parse_int(data.get('id'))
        habito = create_or_update_habito(request.user, data, habito_id=habito_id, partial=False)
        subtareas_list = [sub.obtener_valores() for sub in habito.subtareas.all()]
        return JsonResponse({'status': 'success', 'id': habito.id, 'subtareas': subtareas_list})
    except ServiceError as exc:
        return JsonResponse({'status': 'error', 'error': exc.message}, status=exc.status_code)


@api_login_required
def set_NewHabitoformHabito(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        datos = _parse_json_body(request)
        habito = create_or_update_habito(request.user, datos, habito_id=None, partial=False)
        subtareas_list = [sub.obtener_valores() for sub in habito.subtareas.all()]
        return JsonResponse(
            {
                'mensaje': 'Datos recibidos correctamente',
                'id': habito.id,
                'subtareas': subtareas_list,
            }
        )
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)


@api_login_required
def archivarHabito(request, id_habito):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        datos = _parse_json_body(request)
        baul_id = datos.get('baul') or datos.get('baul_id')
        archive_habito_for_user(request.user, parse_int(id_habito, field_name='id_habito'), baul_id=baul_id)
        return JsonResponse({'mensaje': 'Datos recibidos correctamente'})
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)


@api_login_required
def getOneHistorial(request, id_habito):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        datos = _parse_json_body(request)
        fecha_str = datos.get('fecha')
        if not fecha_str:
            return JsonResponse({'error': "El campo 'fecha' es obligatorio"}, status=400)
        habito_obj = get_habito_for_user(request.user, parse_int(id_habito, field_name='id_habito'))
        fecha_dt = datetime.strptime(fecha_str, '%Y-%m-%d').date()
        _, ini_dia, fin_dia = get_local_day_bounds(fecha_dt)
        objeto_historial = habito_obj.listHabitoHistorial.filter(fecha_inicio__range=(ini_dia, fin_dia))
        if objeto_historial.exists():
            context = {
                'objeto_habito': habito_obj.obtener_valores(),
                'mensaje': 'Datos recibidos correctamente',
                'objeto_historial': objeto_historial.first().obtenerHistorialFormateado(),
            }
        else:
            context = {'mensaje': 'Datos recibidos correctamente'}
        return JsonResponse(context, safe=False)
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)
    except ValueError:
        return JsonResponse({'error': 'Formato de fecha inválido, se espera YYYY-MM-DD'}, status=400)


@api_login_required
def editarDuracionForm_Habito(request, id_habito):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        datos = _parse_json_body(request)
        habito_id = parse_int(id_habito, field_name='id_habito')
        habito, _ = edit_historial_duration_for_user(
            request.user,
            habito_id,
            datos.get('fecha'),
            horas=datos.get('horas', 0),
            minutos=datos.get('minutos', 0),
            segundos=datos.get('segundos', 0),
        )
        return JsonResponse(
            {
                'objetoHabito': habito.obtener_valores(),
                'mensaje': 'Datos recibidos correctamente',
            }
        )
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)


@api_login_required
def delete_habito(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        datos = _parse_json_body(request)
        id_habito = parse_int(datos.get('id'), field_name='id')
        if id_habito is None:
            return JsonResponse({'error': "El campo 'id' es obligatorio"}, status=400)
        delete_habito_for_user(request.user, id_habito)
        return JsonResponse({'mensaje': 'Datos recibidos correctamente'})
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)


@api_login_required
def archivar_habito(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        datos = _parse_json_body(request)
        id_habito = parse_int(datos.get('id'), field_name='id')
        if id_habito is None:
            return JsonResponse({'error': "El campo 'id' es obligatorio"}, status=400)
        baul_id = datos.get('baul') or datos.get('baul_id')
        archive_habito_for_user(request.user, id_habito, baul_id=baul_id)
        return JsonResponse({'mensaje': 'Datos recibidos correctamente'})
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)


@api_login_required
def get_listHabitos_Sort(request):
    qs = request.user.listHabitos.filter(archivado=False).order_by('orden_n', 'id')
    valores = serialize_habitos(request.user, qs)
    return JsonResponse(
        {
            'ListHabitosSort': valores,
            'mensaje': 'Datos recibidos correctamente',
        },
        safe=False,
    )


@api_login_required
def set_listHabitos_Sort(request):
    if request.method != 'POST':
        return JsonResponse({'message': 'Esta vista solo acepta solicitudes POST', 'status': 'error'}, status=405)
    try:
        data = _parse_json_body(request)
        reorder_habitos_for_user(request.user, data)
        return JsonResponse({'message': 'Datos recibidos correctamente', 'status': 'success'})
    except ServiceError as exc:
        return JsonResponse({'message': exc.message, 'status': 'error'}, status=exc.status_code)


def import_json_to_sqlite(data, user):
    for item in data:
        objetivo = item.get('objetivo', 0)
        tipo = TiposHabitos.objects.get(numero=item['type'])
        Habito.objects.create(
            fk_user=user,
            numero=item['id'],
            nombre=item['nombre'],
            work_time=item['work_time'],
            short_break=item['short_break'],
            count=item['count'],
            type=tipo,
            orden_n=item['orden_n'],
            color=item['color'],
            objetivo=objetivo,
            progresion=0,
        )


def import_csv_to_sqlite(reader, usuario):
    for row in reader:
        csv_duracion = row['duracion']
        csv_fecha = row['fecha']
        csv_start_timer = row['start_timer']
        csv_end_timer = row['end_timer']
        csv_d_descanso = row['duracion_descanso']

        horaVacia = '00:00:00'
        id_habito_numero = row['id_habito']
        id_habito = Habito.objects.filter(numero=id_habito_numero, fk_user=usuario).first()

        if id_habito is not None:
            if csv_duracion:
                if csv_duracion == '0':
                    csv_duracion = '0:0:0'
                horas, minutos, segundos = map(int, csv_duracion.split(':'))
                duracion_campo = timedelta(hours=horas, minutes=minutos, seconds=segundos)
            else:
                duracion_campo = timedelta(hours=0, minutes=0, seconds=0)

            if csv_start_timer:
                if csv_start_timer == '0':
                    csv_start_timer = '00:00:00'
                fecha_hora_inicio = timezone.make_aware(
                    datetime.strptime(f'{csv_fecha} {csv_start_timer}', '%Y-%m-%d %H:%M:%S')
                )
            else:
                fecha_hora_inicio = timezone.make_aware(
                    datetime.strptime(f'{csv_fecha} {horaVacia}', '%Y-%m-%d %H:%M:%S')
                )

            if csv_end_timer:
                if csv_end_timer == '0':
                    csv_end_timer = '00:00:00'
                fecha_hora_fin = timezone.make_aware(
                    datetime.strptime(f'{csv_fecha} {csv_end_timer}', '%Y-%m-%d %H:%M:%S')
                )
            else:
                fecha_hora_fin = timezone.make_aware(
                    datetime.strptime(f'{csv_fecha} {horaVacia}', '%Y-%m-%d %H:%M:%S')
                )

            if csv_d_descanso:
                if csv_d_descanso == '0':
                    csv_d_descanso = '0:0:0'
                horas, minutos, segundos = map(int, csv_d_descanso.split(':'))
                d_descanso = timedelta(hours=horas, minutes=minutos, seconds=segundos)
            else:
                d_descanso = timedelta(hours=0, minutes=0, seconds=0)

            Historial_habitos.objects.create(
                fk_habito=id_habito,
                fecha_inicio=fecha_hora_inicio,
                fecha_fin=fecha_hora_fin,
                duracion=duracion_campo,
                duracion_descanso=d_descanso,
            )


def process_csv_file(file):
    decoded_file = file.read().decode('utf-8')
    csv_data = csv.reader(decoded_file.splitlines())
    headers = next(csv_data)
    return [dict(zip(headers, row)) for row in csv_data]


def process_json_file(file):
    decoded_file = file.read().decode('utf-8')
    return json.loads(decoded_file)


@login_required
def importarArchivos(request):
    if request.method == 'POST' and request.FILES.get('archivoCSV') and request.FILES.get('archivoJSON'):
        usuario = request.user
        json_data = process_json_file(request.FILES['archivoJSON'])
        import_json_to_sqlite(json_data, usuario)
        csv_data = process_csv_file(request.FILES['archivoCSV'])
        import_csv_to_sqlite(csv_data, usuario)
    return render(request, 'habitos_app/form_archivos.html')


# ---- Gestión de Tags ----

@api_login_required
def get_tags(request):
    return JsonResponse({'tags': list_tags_for_user(request.user)})


@api_login_required
def crear_tag(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        data = _parse_json_body(request)
        tag = create_tag_for_user(
            request.user,
            data.get('nombre'),
            descripcion=data.get('descripcion', ''),
            color=data.get('color', '#CCCCCC'),
        )
        return JsonResponse({'status': 'success', 'tag': tag})
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)


@api_login_required
def editar_tag(request, tag_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        data = _parse_json_body(request)
        tag = update_tag_for_user(
            request.user,
            tag_id,
            nombre=data.get('nombre'),
            descripcion=data.get('descripcion', ''),
            color=data.get('color', '#CCCCCC'),
        )
        return JsonResponse({'status': 'success', 'tag': tag})
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)


@api_login_required
def eliminar_tag(request, tag_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        delete_tag_for_user(request.user, tag_id)
        return JsonResponse({'status': 'success'})
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)


@api_login_required
def get_habitos_por_tag(request, tag_id):
    try:
        tag = Tag.objects.get(id=tag_id, fk_user=request.user)
    except Tag.DoesNotExist:
        return JsonResponse({'error': 'Tag no encontrado'}, status=404)
    habitos = serialize_habitos(request.user, tag.habitos.filter(fk_user=request.user))
    return JsonResponse({'habitos': habitos, 'tag': tag.obtener_valores()})


@api_login_required
def get_estadisticas_tag(request, tag_id):
    try:
        tag = Tag.objects.get(id=tag_id, fk_user=request.user)
    except Tag.DoesNotExist:
        return JsonResponse({'error': 'Tag no encontrado'}, status=404)

    registros = Historial_habitos.objects.filter(
        fk_habito__fk_user=request.user,
        fk_habito__tags=tag,
    ).distinct()

    total_tiempo = timedelta(0)
    total_sesiones = 0
    historial_por_fecha = {}
    for registro in registros:
        total_tiempo += registro.duracion
        total_sesiones += 1
        fecha_str = registro.tranformarTimeZone(registro.fecha_inicio).strftime('%Y-%m-%d')
        historial_por_fecha[fecha_str] = historial_por_fecha.get(fecha_str, timedelta(0)) + registro.duracion

    tiempo_total_segundos = total_tiempo.total_seconds()
    horas = int(tiempo_total_segundos // 3600)
    minutos = int((tiempo_total_segundos % 3600) // 60)
    historial_formato = sorted(
        [
            {'fecha': fecha, 'minutos': round(dur.total_seconds() / 60, 1)}
            for fecha, dur in historial_por_fecha.items()
        ],
        key=lambda x: x['fecha'],
    )

    return JsonResponse(
        {
            'tag': tag.obtener_valores(),
            'estadisticas': {
                'tiempo_total': {'horas': horas, 'minutos': minutos},
                'sesiones_total': total_sesiones,
                'historial': historial_formato,
            },
        }
    )


@api_login_required
def get_estadisticas_tags(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    try:
        data = _parse_json_body(request)
        tag_id = data.get('tag', '')
        periodo = data.get('periodo', 30)
        response_data = get_statistics_for_user(request.user, periodo=periodo, tag_id=tag_id)
        return JsonResponse(response_data)
    except ServiceError as exc:
        return JsonResponse({'success': False, 'error': exc.message}, status=exc.status_code)
    except Exception as exc:
        return JsonResponse({'success': False, 'error': str(exc)}, status=400)


@api_login_required
def toggle_subtarea(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        datos = _parse_json_body(request)
        result = toggle_subtarea_for_user(request.user, parse_int(datos.get('subtarea_id'), field_name='subtarea_id'))
        return JsonResponse(result)
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)


# ---- Gestión de Baúles ----

@api_login_required
def get_baules(request):
    return JsonResponse({'baules': list_baules_for_user(request.user)})


@api_login_required
def crear_baul(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        data = _parse_json_body(request)
        baul = create_baul_for_user(request.user, data.get('nombre'), color=data.get('color', '#FFFFFF'))
        return JsonResponse({'status': 'success', 'baul': baul})
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)


@api_login_required
def editar_baul(request, baul_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        data = _parse_json_body(request)
        baul = update_baul_for_user(
            request.user,
            baul_id,
            nombre=data.get('nombre'),
            color=data.get('color', '#FFFFFF'),
        )
        return JsonResponse({'status': 'success', 'baul': baul})
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)


@api_login_required
def eliminar_baul(request, baul_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        delete_baul_for_user(request.user, baul_id)
        return JsonResponse({'status': 'success'})
    except ServiceError as exc:
        return JsonResponse({'error': exc.message}, status=exc.status_code)
