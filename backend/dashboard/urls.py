"""URL routes for dashboard reports."""
from django.urls import path

from dashboard.views import (
    dashboard_alert_acknowledge_view,
    dashboard_alert_list_view,
    dashboard_summary_view,
    revenue_forecast_view,
    revenue_target_collection_view,
    revenue_target_detail_view,
    revenue_summary_view,
)

urlpatterns = [
    path("reports/revenue-summary/", revenue_summary_view, name="revenue-summary"),
    path("dashboard/targets/", revenue_target_collection_view, name="revenue-target-list"),
    path(
        "dashboard/targets/<int:target_id>/",
        revenue_target_detail_view,
        name="revenue-target-detail",
    ),
    path("dashboard/summary/", dashboard_summary_view, name="dashboard-summary"),
    path("dashboard/forecast/", revenue_forecast_view, name="dashboard-forecast"),
    path("dashboard/alerts/", dashboard_alert_list_view, name="dashboard-alert-list"),
    path(
        "dashboard/alerts/<int:alert_id>/acknowledge/",
        dashboard_alert_acknowledge_view,
        name="dashboard-alert-acknowledge",
    ),
]
