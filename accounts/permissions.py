"""Role-based access control decorators."""
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.shortcuts import render
from django.urls import reverse


def _role_required(role):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                is_mobile = request.resolver_match.namespace == "mobile"
                login_url = reverse("mobile_login" if is_mobile else "login")
                return redirect_to_login(request.get_full_path(), login_url)
            if request.user.role != role:
                return render(request, "403.html", status=403)
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


admin_required = _role_required("admin")
staff_required = _role_required("staff")
