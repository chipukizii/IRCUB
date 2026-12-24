"""URL routes for audit history."""
from django.urls import path

from audit.views import audit_event_list_view

urlpatterns = [
    path("audit/", audit_event_list_view, name="audit-events"),
]
