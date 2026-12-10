from django.core.paginator import Paginator
from django.shortcuts import redirect
from django.urls import reverse


def go(request, name, *args):
    """Redirect inside whichever admin portal (desktop or mobile) the user is in."""
    namespace = request.resolver_match.namespace
    return redirect(reverse(f"{namespace}:{name}", args=args))


def paginate(request, queryset, per_page=25):
    page = Paginator(queryset, per_page).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return page, params.urlencode()
