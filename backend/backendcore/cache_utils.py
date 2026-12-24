"""Shared cache helpers that preserve database-backed behavior during Redis outages."""
from collections.abc import Callable, Sequence
import logging
from typing import TypeVar

from django.core.cache import cache
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)
CachedValue = TypeVar("CachedValue")


def get_or_build_cached_value(
    key: str,
    builder: Callable[[], CachedValue],
    timeout: int,
) -> CachedValue:
    """Return a cache hit or build the value, falling back to the builder if Redis fails."""
    try:
        cached = cache.get(key)
    except RedisError:
        logger.exception("Redis cache read failed for %s; computing the value from PostgreSQL.", key)
        return builder()
    if cached is not None:
        return cached

    value = builder()
    try:
        cache.set(key, value, timeout=timeout)
    except RedisError:
        logger.exception("Redis cache write failed for %s; returning the computed value.", key)
    return value


def invalidate_cache_keys(keys: Sequence[str]) -> None:
    """Invalidate selected keys and log Redis failures so their TTL remains the fallback."""
    try:
        cache.delete_many(keys)
    except RedisError:
        logger.exception("Redis cache invalidation failed for keys %s.", list(keys))
