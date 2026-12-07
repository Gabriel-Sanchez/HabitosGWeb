import os

os.environ.setdefault('SECRET_KEY', 'test-secret-key-for-local-ci')
os.environ.setdefault('ALLOWED_HOSTS', 'localhost 127.0.0.1 testserver')
os.environ.setdefault('DEBUG', 'True')

from .settings import *  # noqa: F401, F403, E402

MIDDLEWARE = [m for m in MIDDLEWARE if 'whitenoise' not in m.lower()]  # noqa: F405

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': ':memory:',
    }
}

STATICFILES_STORAGE = 'django.contrib.staticfiles.storage.StaticFilesStorage'
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
