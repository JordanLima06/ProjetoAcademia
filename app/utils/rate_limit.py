import math
import threading
import time
from collections import deque
from typing import Deque, Dict, Tuple


class InMemorySlidingWindowLimiter:
    """
    Limitador de taxa em memória baseado em janela deslizante (sliding window),
    utilizando exclusivamente a biblioteca padrão do Python (thread-safe).

    IMPORTANTE — Limitação em ambiente serverless (Vercel):
    O estado reside apenas na memória do processo Python atual. Em execuções
    serverless com múltiplas instâncias simultâneas ou cold starts, esta proteção
    atua apenas em regime best-effort por instância e NÃO oferece rate limiting
    distribuído ou garantido globalmente.
    """

    def __init__(self, max_buckets: int = 5000):
        self._max_buckets = max_buckets
        self._buckets: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def _prune_expired(self, now: float, window_seconds: int) -> None:
        cutoff = now - window_seconds
        expired_keys = [
            key for key, timestamps in self._buckets.items()
            if not timestamps or timestamps[-1] <= cutoff
        ]
        for key in expired_keys:
            self._buckets.pop(key, None)

        # Limite de segurança de memória caso haja alta cardinalidade de chaves
        if len(self._buckets) > self._max_buckets:
            overflow = len(self._buckets) - self._max_buckets
            for key in list(self._buckets.keys())[:overflow]:
                self._buckets.pop(key, None)

    def check_and_record(
        self,
        key: str,
        max_requests: int,
        window_seconds: int,
        now: float = None,
    ) -> Tuple[bool, int]:
        """
        Verifica se a chave ainda possui cota na janela atual e registra a tentativa.

        Retorna:
            (permitido: bool, retry_after_segundos: int)
        """
        if max_requests <= 0 or window_seconds <= 0:
            return True, 0

        current_time = time.monotonic() if now is None else float(now)
        cutoff = current_time - window_seconds

        with self._lock:
            if len(self._buckets) >= self._max_buckets:
                self._prune_expired(current_time, window_seconds)

            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= max_requests:
                oldest = bucket[0]
                retry_after = max(1, int(math.ceil(window_seconds - (current_time - oldest))))
                return False, retry_after

            bucket.append(current_time)
            return True, 0

    def reset(self) -> None:
        """Limpa todos os contadores em memória (útil para isolamento em testes)."""
        with self._lock:
            self._buckets.clear()


password_reset_limiter = InMemorySlidingWindowLimiter()
