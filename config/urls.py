from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView, TemplateView
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/v1/", include("extraction.urls")),
    path("dashboard/", TemplateView.as_view(template_name="extraction/dashboard.html"), name="dashboard"),
    path("", RedirectView.as_view(url="/api/docs/", permanent=False)),
]
