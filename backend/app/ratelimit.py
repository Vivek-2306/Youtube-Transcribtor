import threading
import time
from collections import defaultdict, deque

from .config import get_settings

_hits: dict[str, deque] = defaultdict(deque)
_lock = threading.Lock()


def allow(ip: str) -> bool:
    """Counts one generation request; False once the hourly limit is used up."""
    settings = get_settings()
    limit = settings.rate_limit_per_hour
    if limit <= 0:
        return True
    if settings.queue_backend == "dramatiq":
        import redis

        client = redis.Redis.from_url(settings.redis_url)
        key = f"ratelimit:{ip}:{int(time.time() // 3600)}"
        count = client.incr(key)
        client.expire(key, 3600)
        return count <= limit
    with _lock:
        hits = _hits[ip]
        cutoff = time.monotonic() - 3600
        while hits and hits[0] < cutoff:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(time.monotonic())
        return True
