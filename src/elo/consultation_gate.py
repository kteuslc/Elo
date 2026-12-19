"""Admissao limitada para consultas HTTP; uma operacao por vez."""
from contextlib import contextmanager
from threading import BoundedSemaphore, Lock


class ConsultationBusy(RuntimeError):
    """Fila cheia ou tempo de espera excedido, sem consulta a origem."""


class ConsultationGate:
    def __init__(self, capacity=8, wait_seconds=5):
        # Capacidade inclui a consulta em andamento. Nao garante FIFO.
        self._capacity = BoundedSemaphore(capacity)
        self._lock = Lock()
        self._wait_seconds = wait_seconds

    @contextmanager
    def slot(self):
        if not self._capacity.acquire(blocking=False):
            raise ConsultationBusy()
        try:
            if not self._lock.acquire(timeout=self._wait_seconds):
                raise ConsultationBusy()
            try:
                yield
            finally:
                self._lock.release()
        finally:
            self._capacity.release()
