from django.urls import path

from apps.audit.api.views import (
    AuditLogListView,
    InvoiceAuditTrailView,
    VendorAuditTrailView,
)

urlpatterns = [
    path("logs/", AuditLogListView.as_view(), name="audit-log-list"),
    path("vendor-trail/<int:vendor_id>/", VendorAuditTrailView.as_view(), name="audit-vendor-trail"),
    path("invoice-trail/<int:invoice_id>/", InvoiceAuditTrailView.as_view(), name="audit-invoice-trail"),
]
