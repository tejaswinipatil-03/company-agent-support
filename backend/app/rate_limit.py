"""In-memory sliding-window rate limiting and trusted-proxy client IP extraction."""

from collections import defaultdict, deque
import ipaddress
import threading
import time

from fastapi import HTTPException, Request, status

_TRUSTED_PEER_NETWORKS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)


def _is_trusted_peer(host: str) -> bool:
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(addr in net for net in _TRUSTED_PEER_NETWORKS)


def get_client_ip(request: Request) -> str:
    """Return the client IP, trusting X-Real-IP only from internal Docker/loopback proxies."""
    peer_host = request.client.host if request.client else "unknown"
    if _is_trusted_peer(peer_host):
        real_ip = (request.headers.get("x-real-ip") or "").strip()
        if real_ip:
            try:
                ipaddress.ip_address(real_ip)
                return real_ip
            except ValueError:
                pass
    return peer_host


class SlidingWindowLimiter:
    """Thread-safe in-memory sliding-window counter."""

    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, dq: deque[float], now: float, window_seconds: int) -> None:
        cutoff = now - window_seconds
        while dq and dq[0] <= cutoff:
            dq.popleft()

    def check_and_hit(
        self, key: str, limit: int, window_seconds: int, detail: str
    ) -> None:
        """Record a hit and raise 429 if limit is exceeded within window_seconds."""
        now = time.monotonic()
        with self._lock:
            dq = self._events[key]
            self._prune(dq, now, window_seconds)
            if len(dq) >= limit:
                retry_after = max(1, int(window_seconds - (now - dq[0])))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=detail,
                    headers={"Retry-After": str(retry_after)},
                )
            dq.append(now)

    def check_only(
        self, key: str, limit: int, window_seconds: int, detail: str
    ) -> None:
        """Check if key is currently over limit without recording a new hit."""
        now = time.monotonic()
        with self._lock:
            dq = self._events[key]
            self._prune(dq, now, window_seconds)
            if len(dq) >= limit:
                retry_after = max(1, int(window_seconds - (now - dq[0])))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=detail,
                    headers={"Retry-After": str(retry_after)},
                )

    def record_hit(self, key: str, window_seconds: int) -> None:
        now = time.monotonic()
        with self._lock:
            dq = self._events[key]
            self._prune(dq, now, window_seconds)
            dq.append(now)

    def clear_key(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


login_ip_limiter = SlidingWindowLimiter()
login_email_fail_limiter = SlidingWindowLimiter()
chat_user_limiter = SlidingWindowLimiter()
