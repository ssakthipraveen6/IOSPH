"""Reload the API's inventory when a YAML or hosts file changes.

The worker reloads every minute with its reload_inventory job; the API process has its
own copy, which before this only changed on Inventory -> Reload or a restart.
"""
from __future__ import annotations

from collections.abc import Callable
import logging
import threading
from typing import Any

logger = logging.getLogger(__name__)


class InventoryWatcher:
    """Checks the inventory files every ``interval_s`` seconds; started and stopped with the API."""

    def __init__(self, store: Any, on_reload: Callable[[Any], None], interval_s: float = 60.0) -> None:
        self.store = store
        self.on_reload = on_reload
        self.interval_s = interval_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def check(self) -> bool:
        """Reload if a file changed. True when it reloaded. Never raises."""
        try:
            result = self.store.reload_if_changed()
            if result is None:
                return False
            self.on_reload(result)
        except Exception as exc:  # a share hiccup must not break the API
            logger.warning("Inventory change check failed: %s", exc)
            return False
        if result.errors:
            logger.warning("Inventory reloaded with %d file error(s); those files keep their last good version",
                           len(result.errors))
        else:
            logger.info("Inventory files changed; reloaded")
        return True

    def _run(self) -> None:
        while not self._stop.wait(self.interval_s):
            self.check()

    def start(self) -> None:
        if self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="inventory-watch", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
