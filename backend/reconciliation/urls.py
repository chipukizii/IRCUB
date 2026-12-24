"""URL routes for FMIS journal reconciliation."""
from django.urls import path

from reconciliation.views import (
    fmis_batch_detail_view,
    fmis_batch_list_view,
    fmis_post_daily_view,
)

urlpatterns = [
    path("fmis/batches/", fmis_batch_list_view, name="fmis-batch-list"),
    path("fmis/batches/<int:batch_id>/", fmis_batch_detail_view, name="fmis-batch-detail"),
    path("fmis/post-daily/", fmis_post_daily_view, name="fmis-post-daily"),
]
