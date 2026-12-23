from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.conf.urls.static import static

from apps.core.media import serve_signed_media

# Customize Django Admin branding
admin.site.site_header = "VIMS Administration"
admin.site.site_title = "VIMS Admin"
admin.site.index_title = "Horizon Industrial Parks - AgileTrack"

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("api/v1/", include("apps.users.api.urls")),
    path("api/v1/core/", include("apps.core.api.urls")),
    path("api/v1/access/", include("apps.access.api.urls")),
    path("api/v1/modules/", include("apps.modules.api.urls")),
    path("api/v1/workflow/", include("apps.workflow.api.urls")),
    path("api/v1/invoices/", include("apps.invoices.api.urls")),
    path("api/v1/notifications/", include("apps.notifications.api.urls")),
    path("api/v1/campaigns/", include("apps.campaigns.api.urls")),
    path("api/v1/vendors/", include("apps.vendors.api.urls")),
    path("api/v1/budgets/", include("apps.budgets.api.urls")),
    path("api/v1/finance/", include("apps.finance.api.urls")),
    path("api/v1/dashboard/", include("apps.dashboard.api.urls")),
    path("api/v1/manual-expenses/", include("apps.manual_expenses.api.urls")),
    path("api/v1/document-ingestion/", include("apps.document_ingestion.api.urls")),
    path("api/v1/audit/", include("apps.audit.api.urls")),

    # Uploaded files. nginx hands /media/ here instead of serving the folder,
    # so a signature is checked before the file is released.
    re_path(r"^media/(?P<path>.+)$", serve_signed_media, name="signed-media"),
]

# Note: no static() fallback for MEDIA_URL even in DEBUG -- it would serve the
# upload folders unsigned and quietly undo the check above. serve_signed_media
# streams the file itself when MEDIA_USE_X_ACCEL_REDIRECT is off.
