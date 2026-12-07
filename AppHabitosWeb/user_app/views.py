import json
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db.utils import IntegrityError
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_exempt

from habitos_app.services import ServiceError, get_user_config_data, update_user_config_data
from user_app.auth import api_login_required

from .forms import ProfileForm, ProfileFormHorarioDia, ProfileFormImage, ProfileFormPass, ProfileFormUserE
from .models import ApiToken, Profile


def update_profile(request):
    request_user = request.user
    Obj_user = User.objects.get(username=request_user)
    profile =Profile.objects.get(user = Obj_user)

    if request.method == "POST":

        form = ProfileForm(request.POST, request.FILES)
        if form.is_valid():
            data = form.cleaned_data

            Obj_user.first_name = data['firstname']
            Obj_user.last_name = data['lastname']
        
            Obj_user.save()
            profile.save()

            print(form.cleaned_data)
            return redirect('habitos_home')

        form_image = ProfileFormImage(request.POST, request.FILES)
        if form_image.is_valid():
            data = form_image.cleaned_data

            profile.picture = data['picture']

            profile.save()

            print(form_image.cleaned_data)
            return redirect('habitos_home')

        FormPass = ProfileFormPass(request.POST, request.FILES)
        if FormPass.is_valid():
            data = FormPass.cleaned_data

            currentPass = request.POST['currentPass']
            newPass = request.POST['newPass']
            confirmPass = request.POST['confirmPass']


            if not(Obj_user.check_password(currentPass)):
                return render(request=request, template_name='users/update_profile.html',
                context={'profile': profile, 'user': request.user, 'form':form, 'error': 'Password no coincide'} )

            elif newPass != confirmPass:
                return render(request=request, template_name='users/update_profile.html',
                context={'profile': profile, 'user': request.user, 'form':form, 'error': 'Passwords no coinciden'} )

            else:
                Obj_user.set_password(newPass)
                Obj_user.save()

            print(FormPass.cleaned_data)
            return redirect('logout')

        FormUserE = ProfileFormUserE(request.POST, request.FILES)
        if FormUserE.is_valid():
            data = FormUserE.cleaned_data

            Obj_user.email = request.POST['email']
            Obj_user.username = request.POST['username']

            try:
                Obj_user.save()
            except IntegrityError:
                form = ProfileForm()
                return render(request=request, template_name='users/update_profile.html',
                context={'profile': profile, 'user': request.user, 'form':form, 'error_usuario': 'usuario ya existe'} )

            print(FormUserE.cleaned_data)
            return redirect('habitos_home')
            
        # Manejar configuración de horario del día
        FormHorarioDia = ProfileFormHorarioDia(request.POST)
        if FormHorarioDia.is_valid():
            data = FormHorarioDia.cleaned_data
            
            profile.inicio_dia = data['inicio_dia']
            profile.fin_dia = data['fin_dia']
            profile.save()
            
            print(FormHorarioDia.cleaned_data)
            return redirect('habitos_home')
    else:
        form = ProfileForm()

    return render(request=request, template_name='users/update_profile.html',
    context={'profile': profile, 'user': request.user, 'form':form} )


@api_login_required
def get_user_config(request):
    """Obtener o actualizar la configuración del usuario en formato JSON."""
    if request.method in ('POST', 'PATCH'):
        try:
            datos = json.loads(request.body or b'{}')
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({'error': 'Cuerpo JSON inválido', 'status': 'error'}, status=400)
        try:
            cfg = update_user_config_data(
                request.user,
                inicio_dia=datos.get('inicio_dia'),
                fin_dia=datos.get('fin_dia'),
            )
            return JsonResponse({**cfg, 'status': 'success'})
        except ServiceError as exc:
            return JsonResponse({'error': exc.message, 'status': 'error'}, status=exc.status_code)

    cfg = get_user_config_data(request.user)
    return JsonResponse({**cfg, 'status': 'success'})


@csrf_exempt
def auth_token_view(request):
    """Intercambia username y password por un ApiToken Bearer."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Se espera una solicitud POST'}, status=405)
    try:
        if request.content_type == 'application/json':
            datos = json.loads(request.body or b'{}')
            username = datos.get('username')
            password = datos.get('password')
            name = (datos.get('name') or 'API Token').strip() or 'API Token'
        else:
            username = request.POST.get('username')
            password = request.POST.get('password')
            name = (request.POST.get('name') or 'API Token').strip() or 'API Token'
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'error': 'Cuerpo JSON inválido'}, status=400)

    if not username or not password:
        return JsonResponse({'error': 'username y password son obligatorios'}, status=400)

    user = authenticate(request, username=username, password=password)
    if user is None:
        return JsonResponse({'error': 'Credenciales inválidas'}, status=401)

    token = ApiToken.objects.create(user=user, name=name[:100])
    return JsonResponse(
        {
            'status': 'success',
            'token': token.key,
            'token_id': token.id,
            'name': token.name,
            'user': {
                'id': user.id,
                'username': user.username,
                'first_name': user.first_name,
            },
        },
        status=201,
    )


@api_login_required
def manage_tokens_view(request):
    """Lista los tokens del usuario autenticado o crea uno nuevo."""
    if request.method == 'GET':
        tokens = ApiToken.objects.filter(user=request.user).order_by('-created_at')
        return JsonResponse(
            {
                'tokens': [
                    {
                        'id': t.id,
                        'name': t.name,
                        'prefix': f'{t.key[:8]}...',
                        'is_active': t.is_active,
                        'created_at': t.created_at.isoformat(),
                        'last_used_at': t.last_used_at.isoformat() if t.last_used_at else None,
                    }
                    for t in tokens
                ]
            }
        )
    if request.method == 'POST':
        try:
            datos = json.loads(request.body or b'{}')
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({'error': 'Cuerpo JSON inválido'}, status=400)
        name = (datos.get('name') or 'MCP Token').strip() or 'MCP Token'
        token = ApiToken.objects.create(user=request.user, name=name[:100])
        return JsonResponse(
            {
                'status': 'success',
                'token': token.key,
                'id': token.id,
                'name': token.name,
                'created_at': token.created_at.isoformat(),
            },
            status=201,
        )
    return JsonResponse({'error': 'Método no permitido'}, status=405)


@api_login_required
def revoke_token_view(request, token_id):
    if request.method not in ('DELETE', 'POST'):
        return JsonResponse({'error': 'Método no permitido'}, status=405)
    try:
        token = ApiToken.objects.get(id=token_id, user=request.user)
    except ApiToken.DoesNotExist:
        return JsonResponse({'error': 'Token no encontrado'}, status=404)
    token.delete()
    return JsonResponse({'status': 'success'})


def details_profile(request):
    nombre_usuario = request.user
    profile = Profile.objects.get(user = nombre_usuario)

    context={
        'profile': profile,
        }
    return render(request, 'users/details_profile.html', context )



def login_view(request):
    next_url = request.POST.get('next') or request.GET.get('next') or ''
    if request.method == 'POST':
        if request.content_type == 'application/json':
            import json
            datos = json.loads(request.body)
            username = datos.get('username')
            password = datos.get('password')
        else:
            username = request.POST.get('username')
            password = request.POST.get('password')

        is_api = 'okhttp' in request.headers.get('User-Agent', '').lower() or request.headers.get('Accept') == 'application/json'

        if not username or not password:
            error_msg = 'Nombre de usuario y contraseña son obligatorios'
            if is_api:
                return JsonResponse({'error': error_msg}, status=400)
            return render(request, 'users/login.html', {'error': error_msg, 'next': next_url})

        user = authenticate(request, username=username, password=password)
        if user:
            login(request, user)
            if is_api:
                return JsonResponse({'status': 'success', 'message': 'Sesión iniciada correctamente'})
            if next_url and url_has_allowed_host_and_scheme(
                next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
            ):
                return redirect(next_url)
            return redirect("habitos_home")
        else:
            error_msg = 'Nombre de usuario o contraseña incorrectos'
            if is_api:
                return JsonResponse({'error': error_msg}, status=400)
            return render(request, 'users/login.html', {'error': error_msg, 'next': next_url})
    return render(request, 'users/login.html', {'next': next_url})


@login_required
def logout_view(request):
    logout(request)
    return redirect('login')


def signup(request):
    if request.method == 'POST':
        if request.content_type == 'application/json':
            import json
            datos = json.loads(request.body)
            first_name = datos.get('First_name')
            username = datos.get('username')
            password = datos.get('password')
            password_confirmation = datos.get('password_confirmation')
            email = datos.get('email')
        else:
            first_name = request.POST.get('First_name')
            username = request.POST.get('username')
            password = request.POST.get('password')
            password_confirmation = request.POST.get('password_confirmation')
            email = request.POST.get('email')

        is_api = 'okhttp' in request.headers.get('User-Agent', '').lower() or request.headers.get('Accept') == 'application/json'

        if not first_name or not password or not password_confirmation or not email:
            error_msg = 'Todos los campos son obligatorios'
            if is_api:
                return JsonResponse({'error': error_msg}, status=400)
            return render(request, 'users/signup.html', {'error': error_msg})

        if password != password_confirmation:
            error_msg = 'Las contraseñas no coinciden'
            if is_api:
                return JsonResponse({'error': error_msg}, status=400)
            return render(request, 'users/signup.html', {'error': error_msg})

        # Si el usuario especificó un username personalizado, lo usamos; si no, usamos su nombre de pila
        final_username = username if username and username.strip() else first_name

        try:
            user = User.objects.create_user(username=final_username, password=password)
        except IntegrityError:
            error_msg = 'El nombre de usuario ya está en uso'
            if is_api:
                return JsonResponse({'error': error_msg}, status=400)
            return render(request, 'users/signup.html', {'error': error_msg})

        user.first_name = first_name
        user.email = email
        user.save()
        
        profile = Profile(user=user)
        profile.save()

        if is_api:
            return JsonResponse({'status': 'success', 'message': 'Usuario registrado exitosamente'})
        return redirect('login')
    return render(request, 'users/signup.html')

