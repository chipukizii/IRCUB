"""Root URL configuration for IRCUB Backend."""
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path


def api_index_view(_request):
    """Advertise the backend API's primary browser and provider endpoints."""
    return JsonResponse(
        {
            "service": "IRCUB Backend API",
            "status": "running",
            "endpoints": {
                "csrf": "/api/auth/csrf/",
                "login": "/api/auth/login/",
                "logout": "/api/auth/logout/",
                "current_user": "/api/auth/me/",
                "roles": "/api/admin/roles/",
                "users": "/api/admin/users/",
                "payer_search": "/api/payers/search/?q=<tin|phone|account_no>",
                "payer_self_service": "/api/payers/me/",
                "assessment_create": "/api/assessments/",
                "assessment_csv": "/api/assessments/bulk/",
                "water_accounts": "/api/water/accounts/",
                "water_readings": "/api/water/readings/",
                "water_readings_csv": "/api/water/readings/bulk/",
                "water_cycle_run": "/api/water/cycles/run/",
                "water_cycles": "/api/water/cycles/",
                "revenue_types": "/api/revenue-types/",
                "payment_capture": "/api/payments/capture/",
                "payment_callback": "/api/payments/callback/",
                "payment_bulk": "/api/payments/bulk/",
                "payments": "/api/payments/",
                "exchange_rates": "/api/payments/exchange-rates/",
                "payment_reversals": "/api/payments/reversals/",
                "channel_statements": "/api/payments/statements/",
                "fmis_batches": "/api/fmis/batches/",
                "fmis_post_daily": "/api/fmis/post-daily/",
                "revenue_summary": "/api/reports/revenue-summary/",
                "dashboard_summary": "/api/dashboard/summary/",
                "dashboard_forecast": "/api/dashboard/forecast/",
                "dashboard_alerts": "/api/dashboard/alerts/",
            },
        }
    )


urlpatterns = [
    path("admin/", admin.site.urls),
    path("", api_index_view, name="api-index"),
    path("api/", include("backendcore.api_urls")),
]
