from django.conf import settings


def layout(request):
    """Pick the page shell: the /m/ routes use the mobile app layout."""
    is_mobile = request.path.startswith("/m/")
    return {
        "is_mobile": is_mobile,
        "layout": "layouts/mobile.html" if is_mobile else "layouts/desktop.html",
        "demo_mode": settings.DEMO_MODE,
    }
