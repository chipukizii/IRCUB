"""Shared request-body parsing for backend API views."""
import json
from typing import Any

from django.http import HttpRequest


def read_json_payload(request: HttpRequest) -> Any | None:
    """Decode a JSON request body, returning None when it is malformed."""
    try:
        return json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def read_json_object(request: HttpRequest) -> dict | None:
    """Decode a request body only when it contains a JSON object."""
    payload = read_json_payload(request)
    return payload if isinstance(payload, dict) else None
