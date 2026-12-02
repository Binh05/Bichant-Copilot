import hashlib
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from starlette.requests import Request

from app.core.config import get_settings
from app.core.exceptions import AppException, ErrorCode

_IDENTITY_DOMAIN = b"rate-limit-identity:v1:"
_MAX_TRACKED_IDENTITIES = 20000


@dataclass(frozen=True, slots=True)
class RateLimitPolicy:
    per_minute: int
    burst: int

    @property
    def refill_per_second(self) -> float:
        return self.per_minute / 60


@dataclass(slots=True)
class _Bucket:
    tokens: float
    updated_at: float


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._buckets: dict[tuple[str, str], _Bucket] = {}

    def consume(self, bucket: str, identity: str, policy: RateLimitPolicy) -> None:
        now = self._clock()
        key = (bucket, hash_identity(identity))
        state = self._buckets.get(key)
        if state is None:
            self._evict_if_full(now, policy)
            state = _Bucket(tokens=float(policy.burst), updated_at=now)
            self._buckets[key] = state
        else:
            elapsed = max(now - state.updated_at, 0.0)
            state.tokens = min(float(policy.burst), state.tokens + elapsed * policy.refill_per_second)
            state.updated_at = now
        if state.tokens < 1:
            retry_after = math.ceil((1 - state.tokens) / policy.refill_per_second)
            raise AppException(
                code=ErrorCode.RATE_LIMITED,
                headers={"Retry-After": str(max(retry_after, 1))},
            )
        state.tokens -= 1

    def _evict_if_full(self, now: float, policy: RateLimitPolicy) -> None:
        if len(self._buckets) < _MAX_TRACKED_IDENTITIES:
            return
        idle_for = policy.burst / policy.refill_per_second
        stale = [key for key, state in self._buckets.items() if now - state.updated_at >= idle_for]
        for key in stale:
            del self._buckets[key]
        while len(self._buckets) >= _MAX_TRACKED_IDENTITIES:
            del self._buckets[next(iter(self._buckets))]


@lru_cache
def get_rate_limiter() -> RateLimiter:
    return RateLimiter()


def hash_identity(identity: str) -> str:
    return hashlib.sha256(_IDENTITY_DOMAIN + identity.encode("utf-8")).hexdigest()


def client_identity(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def public_policy() -> RateLimitPolicy:
    current = get_settings()
    return RateLimitPolicy(current.public_rate_limit_per_minute, current.public_rate_limit_burst)


def partner_policy() -> RateLimitPolicy:
    current = get_settings()
    return RateLimitPolicy(current.partner_rate_limit_per_minute, current.partner_rate_limit_burst)


def limit_public(bucket: str) -> Callable[..., None]:
    def dependency(
        request: Request,
        limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    ) -> None:
        limiter.consume(bucket, client_identity(request), public_policy())

    return dependency
