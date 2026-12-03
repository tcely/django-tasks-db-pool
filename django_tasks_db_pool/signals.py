from __future__ import annotations

import signal
import threading
from types import FrameType

from .app_logger import logger


def install_signal_handlers(
    stop_event: threading.Event,
    force_event: threading.Event,
) -> None:
    """
    First signal triggers time-bounded graceful shutdown (`stop_event`).
    Second signal triggers immediate forced shutdown (`force_event`).
    """

    def handle_signal(signum: int, frame: FrameType | None) -> None:
        if stop_event.is_set():
            force_event.set()
            logger.warning(
                'Received second %s - forcing immediate shutdown.',
                signal.strsignal(signum),
            )
            return

        stop_event.set()
        logger.warning(
            'Received %s - starting graceful shutdown (send again to force).',
            signal.strsignal(signum),
        )

    if threading.current_thread() is not threading.main_thread():
        return  # Background-thread callers must use the events for shutdown.

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)
    if hasattr(signal, 'SIGQUIT'):
        signal.signal(signal.SIGQUIT, handle_signal)
