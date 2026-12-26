"""HTTP middleware for local frontend CORS and API abuse throttling."""
import hashlib
import json
import time
from urllib.parse import urlparse

from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest, HttpResponse
from django.utils.cache import patch_vary_headers


class SimpleCorsMiddleware:
    """Add CORS headers only for configured browser origins."""

    def __init__(self, get_response):
        """Store the next middleware or view in Django's request chain."""
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Handle preflight requests and attach allow headers to API responses."""
        if request.method == "OPTIONS":
            response = HttpResponse(status=204)
        else:
            response = self.get_response(request)

        origin = request.headers.get("Origin")
        parsed_origin = urlparse(origin or "")
        origin_is_vercel_preview = (
            parsed_origin.scheme == "https"
            and parsed_origin.netloc.endswith(".vercel.app")
        )
        if origin in settings.CORS_ALLOWED_ORIGINS or origin_is_vercel_preview:
            response["Access-Control-Allow-Origin"] = origin
            response["Access-Control-Allow-Methods"] = "GET, POST, PATCH, OPTIONS"
            response["Access-Control-Allow-Headers"] = (
                "Content-Type, X-CSRFToken, X-Signature, X-Timestamp, "
                "Idempotency-Key, X-Provider-ID"
            )
            response["Access-Control-Allow-Credentials"] = "true"
            patch_vary_headers(response, ("Origin",))
        return response


class ApiRateLimitMiddleware:
    """Apply fixed-window per-client limits to API endpoints using Django cache."""

    def __init__(self, get_response):
        """Store the next middleware or view in Django's request chain."""
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Reject requests above their configured limit and otherwise continue."""
        if not request.path.startswith("/api/") or request.method == "OPTIONS":
            return self.get_response(request)

        limit, window = settings.API_RATE_LIMITS["default"]
        for path, configured_limit in settings.API_RATE_LIMITS.items():
            if path != "default" and request.path == path:
                limit, window = configured_limit
                break

        identity = request.user.pk if request.user.is_authenticated else request.META.get(
            "REMOTE_ADDR", "unknown"
        )
        scope = hashlib.sha256(f"{identity}:{request.path}".encode()).hexdigest()
        bucket = int(time.time() // window)
        cache_key = f"ircub:throttle:{bucket}:{scope}"

        if not cache.add(cache_key, 1, timeout=window + 1):
            try:
                count = cache.incr(cache_key)
            except ValueError:
                cache.add(cache_key, 1, timeout=window + 1)
                count = 1
            if count > limit:
                response = HttpResponse(
                    json.dumps({"error": "Rate limit exceeded. Please retry shortly."}),
                    status=429,
                    content_type="application/json",
                )
                response["Retry-After"] = str(window)
                return response

        return self.get_response(request)
