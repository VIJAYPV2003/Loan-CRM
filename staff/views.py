"""Call centre staff portal. Every query is limited to the signed-in employee's leads."""
from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.permissions import staff_required
from leads import services as lead_services
from leads import stats
from leads.forms import CallForm, FollowUpForm
from leads.models import CallLog, FollowUp, Lead
from loans import services as loan_services
from loans.forms import ApplicationForm, DocumentForm, NoteForm, StatusForm
from loans.models import ApplicationUpdate, Document, LoanApplication, LoanScheme
from portal.utils import paginate


def _own_lead(request, pk):
    return get_object_or_404(Lead, pk=pk, assigned_to=request.user)


def _flash_errors(request, form):
    messages.error(request, " ".join(e for errors in form.errors.values() for e in errors))


def _today_row(user):
    today = timezone.localdate()
    return stats.employee_performance(today, today, [user])[0]


@staff_required
def dashboard(request):
    row = _today_row(request.user)
    due = FollowUp.objects.filter(
        lead__assigned_to=request.user, is_done=False, scheduled_at__date__lte=timezone.localdate()
    ).select_related("lead")
    return render(request, "staff/dashboard.html", {
        "row": row,
        "remaining": max(row["target"] - row["calls"], 0),
        "bar": min(row["percent"], 100),
        "due": due[:10],
        "due_count": due.count(),
        "waiting": Lead.objects.filter(assigned_to=request.user, status="new").count(),
        "pending_docs": Document.objects.filter(lead__assigned_to=request.user, status="pending").count(),
        "rejected_docs": Document.objects.filter(lead__assigned_to=request.user, status="rejected").count(),
    })


@staff_required
def lead_list(request):
    queryset = Lead.objects.filter(assigned_to=request.user).order_by("-assigned_at", "id")
    term = request.GET.get("q", "").strip()
    if term:
        queryset = queryset.filter(Q(name__icontains=term) | Q(phone__icontains=term))
    if request.GET.get("status") in Lead.Status.values:
        queryset = queryset.filter(status=request.GET["status"])
    page, query = paginate(request, queryset)
    return render(request, "staff/leads.html", {
        "page": page, "query": query, "statuses": Lead.Status.choices,
    })


@staff_required
def next_lead(request):
    """Open the next lead to dial: untouched leads first, then retries."""
    mine = Lead.objects.filter(assigned_to=request.user)
    lead = mine.filter(status="new").order_by("assigned_at", "id").first()
    if not lead:
        lead = (mine.filter(status="contacted")
                .exclude(last_called_at__date=timezone.localdate())
                .order_by("last_called_at").first())
    if not lead:
        messages.success(request, "Your calling queue is empty.")
        return redirect("staff:dashboard")
    return redirect("staff:lead_detail", lead.pk)


def _lead_page(request, lead, call_form):
    return render(request, "staff/lead_detail.html", {
        "lead": lead,
        "call_form": call_form,
        "document_form": DocumentForm(),
        "followup_form": FollowUpForm(),
        "missing": loan_services.missing_documents(lead),
        "has_open": lead.applications.filter(status__in=LoanApplication.OPEN_STATUSES).exists(),
        "schemes": LoanScheme.objects.filter(
            loan_type=lead.loan_type, is_active=True, bank__is_active=True).select_related("bank"),
    })


@staff_required
def lead_detail(request, pk):
    return _lead_page(request, _own_lead(request, pk), CallForm())


@staff_required
@require_POST
def log_call(request, pk):
    lead = _own_lead(request, pk)
    form = CallForm(request.POST)
    if not form.is_valid():
        return _lead_page(request, lead, form)
    data = form.cleaned_data
    lead_services.record_call(lead, request.user, data["outcome"], data["remarks"], data["follow_up_at"])
    messages.success(request, f"Call saved for {lead.name}.")
    if "save_next" in request.POST:
        return redirect("staff:next_lead")
    return redirect("staff:lead_detail", pk)


@staff_required
@require_POST
def document_upload(request, pk):
    lead = _own_lead(request, pk)
    form = DocumentForm(request.POST, request.FILES, instance=Document(lead=lead))
    if form.is_valid():
        loan_services.add_document(form.save(commit=False), request.user)
        messages.success(request, "Document uploaded and sent for verification.")
    else:
        _flash_errors(request, form)
    return redirect("staff:lead_detail", pk)


@staff_required
@require_POST
def followup_add(request, pk):
    lead = _own_lead(request, pk)
    form = FollowUpForm(request.POST)
    if form.is_valid():
        followup = form.save(commit=False)
        followup.lead, followup.employee = lead, request.user
        followup.save()
        messages.success(request, "Follow-up scheduled.")
    else:
        _flash_errors(request, form)
    return redirect("staff:lead_detail", pk)


@staff_required
def followup_list(request):
    today = timezone.localdate()
    tab = request.GET.get("tab", "due")
    queryset = FollowUp.objects.filter(lead__assigned_to=request.user).select_related("lead")
    if tab == "upcoming":
        queryset = queryset.filter(is_done=False, scheduled_at__date__gt=today)
    elif tab == "done":
        queryset = queryset.filter(is_done=True).order_by("-done_at")
    else:
        tab = "due"
        queryset = queryset.filter(is_done=False, scheduled_at__date__lte=today)
    page, query = paginate(request, queryset)
    return render(request, "staff/followups.html", {"page": page, "query": query, "tab": tab})


@staff_required
def document_list(request):
    queryset = Document.objects.filter(lead__assigned_to=request.user).select_related("lead")
    status = request.GET.get("status", "")
    if status in Document.Status.values:
        queryset = queryset.filter(status=status)
    page, query = paginate(request, queryset)
    return render(request, "staff/documents.html", {
        "page": page, "query": query, "status": status, "statuses": Document.Status.choices,
    })


@staff_required
def application_new(request, pk):
    lead = _own_lead(request, pk)
    form = ApplicationForm(request.POST or None, instance=LoanApplication(lead=lead),
                           initial={"amount_requested": lead.amount_required})
    if request.method == "POST" and form.is_valid():
        try:
            application = loan_services.create_application(form.save(commit=False), request.user)
            messages.success(request, f"{application.number} created.")
            return redirect("staff:application_detail", application.pk)
        except ValidationError as error:
            form.add_error(None, error)
    return render(request, "portal/form.html", {
        "form": form, "title": f"New loan application: {lead.name}",
    })


@staff_required
def application_list(request):
    queryset = LoanApplication.objects.filter(
        lead__assigned_to=request.user).select_related("lead", "scheme__bank")
    page, query = paginate(request, queryset)
    return render(request, "staff/applications.html", {"page": page, "query": query})


@staff_required
def application_detail(request, pk):
    application = get_object_or_404(
        LoanApplication.objects.select_related("lead", "scheme__bank"),
        pk=pk, lead__assigned_to=request.user,
    )
    choices = loan_services.allowed_transitions(application, request.user)
    status_form = StatusForm(choices=choices)
    if request.method == "POST":
        if "add_note" in request.POST:
            note_form = NoteForm(request.POST)
            if note_form.is_valid():
                ApplicationUpdate.objects.create(
                    application=application, status=application.status,
                    note=note_form.cleaned_data["note"], user=request.user,
                )
                messages.success(request, "Follow-up note added.")
                return redirect("staff:application_detail", pk)
        else:
            status_form = StatusForm(request.POST, choices=choices)
            if status_form.is_valid():
                data = status_form.cleaned_data
                try:
                    loan_services.change_status(
                        application, data["status"], request.user,
                        data["note"], None, data["bank_reference"],
                    )
                    messages.success(request, "Application updated.")
                    return redirect("staff:application_detail", pk)
                except ValidationError as error:
                    status_form.add_error(None, error)
    if status_form and "amount" in status_form.fields:
        del status_form.fields["amount"]  # only admins record amounts
    return render(request, "staff/application_detail.html", {
        "application": application,
        "status_form": status_form if choices else None,
        "note_form": NoteForm(),
        "missing": loan_services.missing_documents(application.lead),
    })


@staff_required
def performance(request):
    today = timezone.localdate()
    periods = [
        ("Today", today, today),
        ("Last 7 days", today - timedelta(days=6), today),
        ("Last 30 days", today - timedelta(days=29), today),
    ]
    return render(request, "staff/performance.html", {
        "periods": [(label, stats.employee_performance(a, b, [request.user])[0]) for label, a, b in periods],
        "trend": stats.daily_calls(14, request.user),
        "outcomes": stats.count_by(
            CallLog.objects.filter(employee=request.user,
                                   called_at__date__gte=today - timedelta(days=29)),
            "outcome", CallLog.Outcome.choices),
    })
