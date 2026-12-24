"""URL routes for payer lookup and self-service."""
from django.urls import path

from payers.views import (
    payer_create_view,
    payer_duplicate_review_list_view,
    payer_duplicate_review_update_view,
    payer_search_view,
    payer_self_service_view,
    payer_update_view,
)

urlpatterns = [
    path("payers/", payer_create_view, name="payer-create"),
    path("payers/search/", payer_search_view, name="payer-search"),
    path("payers/me/", payer_self_service_view, name="payer-self-service"),
    path("payers/duplicates/", payer_duplicate_review_list_view, name="payer-duplicate-reviews"),
    path(
        "payers/duplicates/<int:review_id>/",
        payer_duplicate_review_update_view,
        name="payer-duplicate-review-update",
    ),
    path("payers/<int:payer_id>/", payer_update_view, name="payer-update"),
]
