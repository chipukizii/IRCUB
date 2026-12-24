"""URL routes for assessments, water readings, monthly billing, and statements."""
from django.urls import path

from billing.views import (
    assessment_bulk_upload_view,
    assessment_create_view,
    assessment_list_view,
    billing_cycle_list_view,
    billing_cycle_release_view,
    billing_cycle_review_view,
    billing_cycle_run_view,
    meter_reading_bulk_upload_view,
    meter_reading_create_view,
    meter_reading_list_view,
    water_account_create_view,
    water_account_list_view,
    water_statement_view,
)

urlpatterns = [
    path("assessments/", assessment_list_view, name="assessment-list"),
    path("assessments/create/", assessment_create_view, name="assessment-create"),
    path("assessments/bulk/", assessment_bulk_upload_view, name="assessment-bulk"),
    path("water/accounts/", water_account_list_view, name="water-account-list"),
    path("water/accounts/create/", water_account_create_view, name="water-account-create"),
    path("water/readings/", meter_reading_list_view, name="meter-reading-list"),
    path("water/readings/create/", meter_reading_create_view, name="meter-reading-create"),
    path("water/readings/bulk/", meter_reading_bulk_upload_view, name="meter-reading-bulk"),
    path("water/cycles/", billing_cycle_list_view, name="billing-cycle-list"),
    path("water/cycles/run/", billing_cycle_run_view, name="billing-cycle-run"),
    path(
        "water/cycles/<int:cycle_id>/review/",
        billing_cycle_review_view,
        name="billing-cycle-review",
    ),
    path(
        "water/cycles/<int:cycle_id>/release/",
        billing_cycle_release_view,
        name="billing-cycle-release",
    ),
    path("water/statements/<int:payer_id>/", water_statement_view, name="water-statement"),
]
