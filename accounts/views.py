from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from loans.models import Document


def _landing(user, mobile=False):
    if user.is_admin_role:
        return "mobile:dashboard" if mobile else "portal:dashboard"
    return "staff:dashboard"


def home(request):
    if request.user.is_authenticated:
        return redirect(_landing(request.user))
    return redirect("login")


def login_view(request, mobile=False):
    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        login(request, user)
        next_url = request.GET.get("next", "")
        if url_has_allowed_host_and_scheme(next_url, {request.get_host()}, request.is_secure()):
            return redirect(next_url)
        return redirect(_landing(user, mobile))
    return render(request, "login.html", {"form": form, "mobile_login": mobile})


@require_POST
def logout_view(request):
    mobile = request.POST.get("mobile") == "1"
    logout(request)
    return redirect("mobile_login" if mobile else "login")


@login_required
def document_file(request, pk):
    """Customer documents are private: admins, or the staff member who owns the lead."""
    document = get_object_or_404(Document.objects.select_related("lead"), pk=pk)
    if not request.user.is_admin_role and document.lead.assigned_to_id != request.user.id:
        raise Http404
    try:
        handle = document.file.open("rb")
    except (FileNotFoundError, ValueError):
        raise Http404("File is no longer on the server.")
    return FileResponse(handle, filename=document.file.name.rsplit("/", 1)[-1])
