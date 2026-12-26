from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.common.admin_login import throttled
from apps.common.metrics import metrics_view

admin.site.login = throttled(admin.site.login)

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("api/health/", include("apps.common.urls")),
    path("api/auth/", include("apps.accounts.urls")),
    path("api/users/", include("apps.accounts.profile_urls")),
    path("api/catalog/", include("apps.catalog.urls")),
    path("api/waitroom/", include("apps.waitroom.urls")),
    path("api/", include("apps.bookings.urls")),
    # Prometheus metrics live under /internal/. Nginx blocks this prefix from the public (Phase 2).
    path("internal/metrics", metrics_view, name="metrics"),
]

handler400 = "apps.common.error_views.bad_request"
handler403 = "apps.common.error_views.permission_denied"
handler404 = "apps.common.error_views.not_found"
handler500 = "apps.common.error_views.server_error"

if settings.API_DOCS_ENABLED:
    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    ]
