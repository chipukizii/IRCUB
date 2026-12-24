"""Aggregate domain API routes under the version-one API prefix."""
from django.urls import include, path

urlpatterns = [
    path("", include("accounts.urls")),
    path("", include("payers.urls")),
    path("", include("revenue.urls")),
    path("", include("billing.urls")),
    path("", include("payments.urls")),
    path("", include("reconciliation.urls")),
    path("", include("dashboard.urls")),
    path("", include("audit.urls")),
]
