import json
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from habitos_app.models import Habito, Historial_habitos
from habitos_app.services import actualizar_estadisticas_tag, get_local_day_bounds
from user_app.auth import api_login_required


@login_required
def ventana_pomodoro(request, id_habito):
    filtroObjetotHabito = get_object_or_404(Habito, id=id_habito, fk_user=request.user)
    return render(request, 'pomodoro_app/pomodoro.html', {'objHabito': filtroObjetotHabito.obtener_valores()})


@login_required
def ventana_stopwatch(request, id_habito):
    filtroObjetotHabito = get_object_or_404(Habito, id=id_habito, fk_user=request.user)
    return render(request, 'pomodoro_app/stopWatch.html', {'objHabito': filtroObjetotHabito.obtener_valores()})


@api_login_required
def set_Inicio_Habito(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        datos = json.loads(request.body or b'{}')
        id_habito = int(datos['id_habito'])
        obj_habito = Habito.objects.get(id=id_habito, fk_user=request.user)
    except Habito.DoesNotExist:
        return JsonResponse({'error': 'Hábito no encontrado'}, status=404)
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        return JsonResponse({'error': 'id_habito inválido'}, status=400)

    fecha_actual_utc = timezone.now()
    _, ini_dia, fin_dia = get_local_day_bounds()
    qs = Historial_habitos.objects.filter(fk_habito=obj_habito, fecha_inicio__range=(ini_dia, fin_dia))
    if not qs.exists():
        nuevo_historial = Historial_habitos.objects.create(
            fk_habito=obj_habito,
            fecha_inicio=fecha_actual_utc,
            fecha_fin=fecha_actual_utc,
            duracion=timedelta(0),
            duracion_descanso=timedelta(0),
        )
        return JsonResponse({
            'mensaje': 'Datos recibidos correctamente',
            'nuevo_historial': nuevo_historial.obtenerHistorialFormateado(),
        })
    return JsonResponse({'mensaje': 'Datos recibidos correctamente'})


@api_login_required
def set_tiempo_Habito(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        datos = json.loads(request.body or b'{}')
        id_habito = int(datos['id_habito'])
        segundos = int(datos['tiempo_habito'])
        obj_habito = Habito.objects.get(id=id_habito, fk_user=request.user)
    except Habito.DoesNotExist:
        return JsonResponse({'error': 'Hábito no encontrado'}, status=404)
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        return JsonResponse({'error': 'Datos inválidos'}, status=400)

    fecha_actual_utc = timezone.now()
    fecha_actual_date, ini_dia, fin_dia = get_local_day_bounds()
    qs = Historial_habitos.objects.filter(fk_habito=obj_habito, fecha_inicio__range=(ini_dia, fin_dia))
    if qs.exists():
        hist = qs.first()
        delta = timedelta(seconds=segundos)
        hist.fecha_fin = fecha_actual_utc
        hist.duracion = hist.duracion + delta
        hist.save()
        actualizar_estadisticas_tag(obj_habito, delta, fecha_actual_date)
        return JsonResponse({
            'mensaje': 'Datos recibidos correctamente',
            'nuevo_historial': hist.obtenerHistorialFormateado(),
        })
    return JsonResponse({'mensaje': 'Datos recibidos correctamente'})


@api_login_required
def set_descanso_Habito(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        datos = json.loads(request.body or b'{}')
        id_habito = int(datos['id_habito'])
        segundos = int(datos['tiempo_descanso'])
        obj_habito = Habito.objects.get(id=id_habito, fk_user=request.user)
    except Habito.DoesNotExist:
        return JsonResponse({'error': 'Hábito no encontrado'}, status=404)
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        return JsonResponse({'error': 'Datos inválidos'}, status=400)

    fecha_actual_utc = timezone.now()
    _, ini_dia, fin_dia = get_local_day_bounds()
    qs = Historial_habitos.objects.filter(fk_habito=obj_habito, fecha_inicio__range=(ini_dia, fin_dia))
    if qs.exists():
        hist = qs.first()
        hist.fecha_fin = fecha_actual_utc
        hist.duracion_descanso = hist.duracion_descanso + timedelta(seconds=segundos)
        hist.save()
        return JsonResponse({
            'mensaje': 'Datos recibidos correctamente',
            'nuevo_historial': hist.obtenerHistorialFormateado(),
        })
    return JsonResponse({'mensaje': 'Datos recibidos correctamente'})


@api_login_required
def set_fin_Habito(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        datos = json.loads(request.body or b'{}')
        id_habito = int(datos['id_habito'])
        obj_habito = Habito.objects.get(id=id_habito, fk_user=request.user)
    except Habito.DoesNotExist:
        return JsonResponse({'error': 'Hábito no encontrado'}, status=404)
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        return JsonResponse({'error': 'id_habito inválido'}, status=400)

    fecha_actual_utc = timezone.now()
    fecha_actual_date, ini_dia, fin_dia = get_local_day_bounds()
    qs = Historial_habitos.objects.filter(fk_habito=obj_habito, fecha_inicio__range=(ini_dia, fin_dia))
    if qs.exists():
        hist = qs.first()
        hist.fecha_fin = fecha_actual_utc
        hist.save()
        return JsonResponse({
            'mensaje': 'Datos recibidos correctamente',
            'nuevo_historial': hist.obtenerHistorialFormateado(),
        })

    duracion_calc = timedelta(minutes=obj_habito.work_time * obj_habito.count) if obj_habito.work_time else timedelta(0)
    nuevo_historial = Historial_habitos.objects.create(
        fk_habito=obj_habito,
        fecha_inicio=fecha_actual_utc - duracion_calc,
        fecha_fin=fecha_actual_utc,
        duracion=duracion_calc,
        duracion_descanso=timedelta(0),
    )
    actualizar_estadisticas_tag(obj_habito, duracion_calc, fecha_actual_date)
    return JsonResponse({
        'mensaje': 'Datos recibidos correctamente',
        'nuevo_historial': nuevo_historial.obtenerHistorialFormateado(),
    })
