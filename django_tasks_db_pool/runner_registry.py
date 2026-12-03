from __future__ import annotations

import asyncio
import threading

from .app_logger import logger


class ThreadRunnerRegistry:
    """
    Manages one persistent Python 3.11+ asyncio.Runner per worker thread
    and guarantees deterministic cleanup of all event loops on shutdown.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._runners: dict[int, asyncio.Runner] = {}

    def get_for_current_thread(self) -> asyncio.Runner:
        tid = threading.get_ident()
        with self._lock:
            runner = self._runners.get(tid)
            if runner is None:
                runner = asyncio.Runner()
                self._runners[tid] = runner
            return runner

    def close_all(self) -> None:
        with self._lock:
            runners = list(self._runners.values())
            self._runners.clear()

        for runner in runners:
            try:
                runner.close()
            except Exception:
                logger.exception('Failed to close thread asyncio.Runner cleanly')
