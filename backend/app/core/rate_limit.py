import time
from collections import defaultdict, deque
from typing import Deque, Dict
from fastapi import HTTPException, Request, status


class SlidingWindowRateLimiter:
    def __init__(self, max_requests: int = 60, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        bucket = self._hits[key]
        cutoff = now - self.window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please slow down and try again shortly.",
            )
        bucket.append(now)


auth_limiter = SlidingWindowRateLimiter(max_requests=30, window_seconds=60)
public_apply_limiter = SlidingWindowRateLimiter(max_requests=20, window_seconds=60)


def rate_limit_auth(request: Request) -> None:
    client = request.client.host if request.client else "unknown"
    auth_limiter.check(f"auth:{client}")


def rate_limit_public_apply(request: Request) -> None:
    client = request.client.host if request.client else "unknown"
    public_apply_limiter.check(f"apply:{client}")

