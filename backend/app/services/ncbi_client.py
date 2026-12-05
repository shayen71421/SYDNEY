"""Shared, rate-limited and retrying client for NCBI E-utilities."""

import asyncio
import random
import threading
import time
from collections.abc import Callable
from typing import Any

import httpx

from app.core.config import settings


RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
MAX_RETRIES = 3
BACKOFF_BASE_SECONDS = 0.5


class NCBIRequestError(RuntimeError):
    """Raised after a transient NCBI failure exhausts its retry budget."""


class _SharedRateLimiter:
    """Serialize request starts across both services and worker threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_request_at: float | None = None

    def call(
        self,
        minimum_interval: float,
        operation: Callable[[], httpx.Response],
    ) -> httpx.Response:
        with self._lock:
            now = time.monotonic()
            if self._last_request_at is not None:
                remaining = minimum_interval - (now - self._last_request_at)
                if remaining > 0:
                    time.sleep(remaining)
            self._last_request_at = time.monotonic()
            # Keep the lock through the request so another worker cannot claim
            # the next slot before this worker has actually started its call.
            return operation()

    def reset(self) -> None:
        """Reset shared timing state for deterministic tests."""
        with self._lock:
            self._last_request_at = None


_rate_limiter = _SharedRateLimiter()


def _minimum_interval() -> float:
    return 0.12 if settings.ncbi_api_key else 0.35


def ncbi_get(
    url: str,
    *,
    params: dict[str, Any],
    timeout: float = 15,
) -> httpx.Response:
    """Issue a paced E-utilities GET and retry transient failures."""
    request_params = dict(params)
    if settings.ncbi_api_key:
        request_params["api_key"] = settings.ncbi_api_key

    for attempt in range(MAX_RETRIES + 1):
        try:
            response = _rate_limiter.call(
                _minimum_interval(),
                lambda: httpx.get(url, params=request_params, timeout=timeout),
            )
        except httpx.TransportError as exc:
            if attempt >= MAX_RETRIES:
                raise NCBIRequestError(
                    f"NCBI request failed after {MAX_RETRIES} retries: {exc}"
                ) from exc
            _backoff(attempt)
            continue

        if response.status_code not in RETRYABLE_STATUS_CODES:
            return response
        if attempt >= MAX_RETRIES:
            raise NCBIRequestError(
                f"NCBI returned HTTP {response.status_code} after {MAX_RETRIES} retries"
            )
        _backoff(attempt)

    raise AssertionError("Unreachable retry loop exit")


async def ncbi_get_async(
    url: str,
    *,
    params: dict[str, Any],
    timeout: float = 15,
) -> httpx.Response:
    """Async-safe wrapper for services that need to call E-utilities."""
    return await asyncio.to_thread(
        ncbi_get,
        url,
        params=params,
        timeout=timeout,
    )


def _backoff(retry_index: int) -> None:
    delay = BACKOFF_BASE_SECONDS * (2**retry_index)
    jitter = random.uniform(0.0, delay * 0.1)
    time.sleep(delay + jitter)
