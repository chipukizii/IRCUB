"""URL routes for revenue type choices."""
from django.urls import path

from revenue.views import revenue_type_detail_view, revenue_types_view

urlpatterns = [
    path("revenue-types/", revenue_types_view, name="revenue-types"),
    path(
        "revenue-types/<str:revenue_code>/",
        revenue_type_detail_view,
        name="revenue-type-detail",
    ),
]
