from __future__ import annotations

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = 'django-tasks-db-pool-test-secret-key'
DEBUG = False
USE_TZ = True

ALLOWED_HOSTS = ['*']

INSTALLED_APPS = [
    'django.contrib.contenttypes',
    'django.contrib.auth',
    'django_tasks_db',
    'django_tasks_db_pool',
    'tests',
]

DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db-test.sqlite3',
        'OPTIONS': {
            'timeout': 5,
        },
        'TEST': {
            'NAME': BASE_DIR / 'db-test.sqlite3',
            'OPTIONS': {
                'timeout': 5,
            },
        },
    }
}

TASKS = {
    'default': {
        'BACKEND': 'django_tasks_db.DatabaseBackend',
        'QUEUES': ['default', 'emails'],
    }
}

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
        },
    },
    'loggers': {
        'django.tasks': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
        'django_tasks_db_pool': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
    },
}
