"""URL routes for payment capture, listing, and provider callbacks."""
from django.urls import path

from payments.views import (
    payment_bulk_upload_view,
    payment_callback_view,
    payment_capture_view,
    payment_list_view,
    payment_status_check_view,
    payment_reversal_request_view,
    payment_reversal_list_view,
    payment_reversal_decision_view,
    channel_statement_upload_view,
    channel_statement_list_view,
    channel_statement_detail_view,
    daily_payment_reconciliation_view,
    exchange_rate_list_view,
)

urlpatterns = [
    path("payments/capture/", payment_capture_view, name="payment-capture"),
    path("payments/callback/", payment_callback_view, name="payment-callback"),
    path("payments/bulk/", payment_bulk_upload_view, name="payment-bulk"),
    path("payments/", payment_list_view, name="payment-list"),
    path("payments/exchange-rates/", exchange_rate_list_view, name="payment-exchange-rates"),
    path("payments/reversals/", payment_reversal_list_view, name="payment-reversal-list"),
    path(
        "payments/reversals/<int:reversal_id>/decision/",
        payment_reversal_decision_view,
        name="payment-reversal-decision",
    ),
    path(
        "payments/<int:payment_id>/reversal-requests/",
        payment_reversal_request_view,
        name="payment-reversal-request",
    ),
    path(
        "payments/<int:payment_id>/check-status/",
        payment_status_check_view,
        name="payment-status-check",
    ),
    path("payments/statements/", channel_statement_list_view, name="channel-statement-list"),
    path(
        "payments/statements/upload/",
        channel_statement_upload_view,
        name="channel-statement-upload",
    ),
    path(
        "payments/statements/<int:statement_id>/",
        channel_statement_detail_view,
        name="channel-statement-detail",
    ),
    path(
        "payments/reconciliation/daily/",
        daily_payment_reconciliation_view,
        name="daily-payment-reconciliation",
    ),
]
