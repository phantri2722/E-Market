"""Graceful stop for the relay and the workers.

Docker, Kubernetes, and systemd stop a process with SIGTERM. Python only turns Ctrl+C (SIGINT) into
``KeyboardInterrupt``, so without this a worker would be killed mid-loop. Mapping SIGTERM to the same
exception reuses each worker's existing clean exit: the ``with connect()`` block closes the broker
connection, and a message that was not acknowledged yet is redelivered to the next worker.
"""

import logging
import signal

logger = logging.getLogger(__name__)


def stop_on_sigterm() -> None:
    """Call from the main thread of a long-running process."""

    def handle(signum: int, _frame: object) -> None:
        logger.info("shutdown_requested signal=%s", signal.Signals(signum).name)
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, handle)
