from django.conf import settings
from django.urls import include, path, re_path
from django.views.generic import RedirectView
from django.views.static import serve

urlpatterns = [
    # Legacy monolith image URLs (/images/<file>) -> static images.
    re_path(r"^images/(?P<path>.+)$", RedirectView.as_view(url="/static/images/%(path)s", permanent=True)),
    path("", include("storefront.urls")),
]

if not settings.WHITENOISE_INSTALLED:
    urlpatterns += [re_path(r"^static/(?P<path>.+)$", serve, {"document_root": settings.STATICFILES_DIRS[0]})]
