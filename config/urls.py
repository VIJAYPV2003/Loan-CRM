from django.urls import include, path
from django.views.generic import TemplateView

from accounts import views as accounts_views
from portal.urls import urlpatterns as portal_patterns

urlpatterns = [
    path("", accounts_views.home, name="home"),
    path("login/", accounts_views.login_view, name="login"),
    path("logout/", accounts_views.logout_view, name="logout"),
    path("documents/<int:pk>/file/", accounts_views.document_file, name="document_file"),
    # One set of admin views, mounted twice: desktop and mobile app layout.
    path("panel/", include((portal_patterns, "portal"), namespace="portal")),
    path("m/login/", accounts_views.login_view, {"mobile": True}, name="mobile_login"),
    path("m/", include((portal_patterns, "portal"), namespace="mobile")),
    path("mobile-preview/", TemplateView.as_view(template_name="mobile_preview.html"), name="mobile_preview"),
    path("staff/", include("staff.urls")),
]
