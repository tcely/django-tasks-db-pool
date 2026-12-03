from __future__ import annotations

from django.apps import AppConfig

from .label import LABEL


class TasksDBPoolAppConfig(AppConfig):
    name = 'django_tasks_db_pool'
    label = LABEL
    verbose_name = 'Tasks Database Backend Worker Pool'
