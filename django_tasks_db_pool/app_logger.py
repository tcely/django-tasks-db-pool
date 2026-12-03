from __future__ import annotations

import logging

from django_tasks_db.compat import TASKS_LOGGER

from .label import LABEL

POOL_LOGGER = LABEL

logger = logging.getLogger(POOL_LOGGER)
tasks_logger = logging.getLogger(TASKS_LOGGER)
