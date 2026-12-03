from __future__ import annotations

import asyncio
import time
from typing import Any

from django.tasks import TaskContext, task


@task()
def sync_add(a: int, b: int) -> int:
    return a + b


@task()
async def async_add(a: int, b: int) -> int:
    await asyncio.sleep(0.01)
    return a + b


@task(takes_context=True)
async def async_context_task(context: TaskContext[..., Any]) -> str:
    await asyncio.sleep(0.01)
    return context.task_result.id


@task()
async def async_failing_task() -> None:
    await asyncio.sleep(0.01)
    raise ValueError('Async task exploded')


@task()
async def async_sleep(seconds: float) -> float:
    await asyncio.sleep(seconds)
    return seconds


@task()
def sync_sleep(seconds: float) -> float:
    time.sleep(seconds)
    return seconds


@task()
def abort_thread_task() -> None:
    raise BaseException('Simulated fatal thread abort')
