import threading
from pynput import mouse


class ClickCounter:
    """
    Counts mouse clicks globally (even when the app isn't focused).
    Call start() once; read and reset the count periodically with pop_count().
    """

    def __init__(self):
        self._count = 0
        self._lock = threading.Lock()
        self._listener = None

    def _on_click(self, x, y, button, pressed):
        if pressed:
            with self._lock:
                self._count += 1

    def start(self):
        if self._listener is not None:
            return  # already running
        self._listener = mouse.Listener(on_click=self._on_click)
        self._listener.start()

    def stop(self):
        if self._listener is not None:
            self._listener.stop()
            self._listener = None

    def pop_count(self) -> int:
        """Returns the click count since the last call, then resets it to zero."""
        with self._lock:
            count = self._count
            self._count = 0
        return count

    def peek_count(self) -> int:
        """Returns the current count without resetting it."""
        with self._lock:
            return self._count