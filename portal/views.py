"""Admin portal. The same views serve /panel/ (desktop) and /m/ (mobile app layout)."""
import csv
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.core.exceptions import ValidationError
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import User
from accounts.permissions import admin_required
from leads import services as lead_services
from leads import stats
from leads.forms import DistributeForm, FollowUpForm, LeadForm, UploadForm, active_staff
from leads.models import CallLog, FollowUp, Lead, LoanType
from loans import services as loan_services
from loans.forms import ApplicationForm, BankForm, DocumentForm, NoteForm, SchemeForm, StatusForm
from loans.models import ApplicationUpdate, Bank, Document, LoanApplication, LoanScheme

from .forms import EmployeeForm
from .utils import go, paginate


def _form_page(request, form, title, **extra):
    return render(request, "portal/form.html", {"form": form, "title": title, **extra})


def _search(queryset, term, *fields):
    if not term:
        return queryset
    query = Q()
    for field in fields:
        query |= Q(**{f"{field}__icontains": term})
    return queryset.filter(query)


@admin_required
def dashboard(request):
    today = timezone.localdate()
    rows = stats.employee_performance(today, today)
    calls = sum(r["calls"] for r in rows)
    target = sum(r["target"] for r in rows)
    disbursed = LoanApplication.objects.filter(disbursed_at__isnull=False).aggregate(
        count=Count("id"), amount=Sum("amount_disbursed")
    )
    cards = [
        ("Calls today", calls, f"of {target} target", "targets"),
        ("Total leads", Lead.objects.count(),
         f"{Lead.objects.filter(assigned_to__isnull=True, status='new').count()} unassigned", "leads"),
        ("Customers", Lead.objects.filter(status__in=Lead.CUSTOMER_STATUSES).count(),
         "interested and beyond", "customers"),
        ("Follow-ups due",
         FollowUp.objects.filter(is_done=False, scheduled_at__date__lte=today).count(),
         "today and overdue", "followups"),
        ("Documents to verify", Document.objects.filter(status="pending").count(), "pending", "documents"),
        ("Open applications",
         LoanApplication.objects.filter(status__in=["draft", "submitted", "under_review"]).count(),
         "before approval", "applications"),
        ("Loans disbursed", disbursed["count"], f"Rs {(disbursed['amount'] or 0) / 100000:,.1f} lakh",
         "approvals"),
    ]
    return render(request, "portal/dashboard.html", {
        "cards": cards,
        "rows": rows[:8],
        "trend": stats.daily_calls(7),
        "funnel": stats.count_by(Lead.objects.all(), "status", Lead.Status.choices),
        "percent": min(round(calls * 100 / target), 100) if target else 0,
    })


@admin_required
def menu(request):
    return render(request, "portal/menu.html")


# ---------- Leads ----------
def _filtered_leads(request, queryset):
    queryset = _search(queryset, request.GET.get("q", "").strip(), "name", "phone", "city")
    if request.GET.get("status") in Lead.Status.values:
        queryset = queryset.filter(status=request.GET["status"])
    if request.GET.get("loan_type") in LoanType.values:
        queryset = queryset.filter(loan_type=request.GET["loan_type"])
    employee = request.GET.get("employee", "")
    if employee == "none":
        queryset = queryset.filter(assigned_to__isnull=True)
    elif employee.isdigit():
        queryset = queryset.filter(assigned_to_id=employee)
    return queryset


@admin_required
def lead_list(request):
    page, query = paginate(request, _filtered_leads(request, Lead.objects.select_related("assigned_to")))
    return render(request, "portal/leads.html", {
        "page": page, "query": query, "employees": active_staff(),
        "statuses": Lead.Status.choices, "loan_types": LoanType.choices,
    })


@admin_required
@require_POST
def lead_bulk(request):
    ids = [i for i in request.POST.getlist("lead") if i.isdigit()]
    target = request.POST.get("employee", "")
    if not ids:
        messages.error(request, "Select at least one lead.")
    elif target == "none":
        count = lead_services.assign_leads(ids, None)
        messages.success(request, f"{count} lead(s) returned to the unassigned pool.")
    elif target.isdigit():
        employee = get_object_or_404(active_staff(), pk=target)
        count = lead_services.assign_leads(ids, employee)
        messages.success(request, f"{count} lead(s) assigned to {employee}.")
    else:
        messages.error(request, "Choose who to assign the leads to.")
    return go(request, "leads")


@admin_required
def lead_edit(request, pk=None):
    lead = get_object_or_404(Lead, pk=pk) if pk else None
    form = LeadForm(request.POST or None, instance=lead)
    if request.method == "POST" and form.is_valid():
        lead = form.save()
        messages.success(request, "Lead saved.")
        return go(request, "lead_detail", lead.pk)
    return _form_page(request, form, "Edit lead" if pk else "Add lead")


@admin_required
def lead_upload(request):
    form = UploadForm(request.POST or None, request.FILES or None)
    result = None
    if request.method == "POST" and form.is_valid():
        try:
            created, skipped = lead_services.import_leads(form.cleaned_data["file"])
            result = {"created": created, "skipped": skipped[:100], "skipped_count": len(skipped)}
        except ValueError as error:
            form.add_error("file", str(error))
    return render(request, "portal/upload.html", {"form": form, "result": result})


@admin_required
def lead_template(request):
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="lead_template.csv"'
    writer = csv.writer(response)
    writer.writerow(lead_services.IMPORT_COLUMNS)
    writer.writerow(["Anil Kumar", "9847000001", "anil@example.com", "Kochi", "personal", 300000, 35000, "Website"])
    writer.writerow(["Meera Nair", "9847000002", "", "Thrissur", "home", 2500000, 60000, "Referral"])
    return response


@admin_required
def distribute(request):
    form = DistributeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        given = lead_services.distribute_leads(
            form.cleaned_data["employees"], form.cleaned_data["per_employee"],
            form.cleaned_data["loan_type"],
        )
        total = sum(given.values())
        if total:
            messages.success(request, f"{total} leads distributed to {sum(1 for n in given.values() if n)} employee(s).")
        else:
            messages.error(request, "Nothing to assign: queues are full or the unassigned pool is empty.")
        return go(request, "distribute")
    queues = active_staff().annotate(
        waiting=Count("leads", filter=Q(leads__status="new")), total=Count("leads")
    )
    return render(request, "portal/distribute.html", {
        "form": form, "queues": queues,
        "pool": Lead.objects.filter(assigned_to__isnull=True, status="new").count(),
    })


@admin_required
def lead_detail(request, pk):
    lead = get_object_or_404(Lead.objects.select_related("assigned_to"), pk=pk)
    return render(request, "portal/lead_detail.html", {
        "lead": lead,
        "document_form": DocumentForm(),
        "followup_form": FollowUpForm(),
        "missing": loan_services.missing_documents(lead),
        "has_open": lead.applications.filter(status__in=LoanApplication.OPEN_STATUSES).exists(),
    })


@admin_required
@require_POST
def document_upload(request, pk):
    lead = get_object_or_404(Lead, pk=pk)
    form = DocumentForm(request.POST, request.FILES, instance=Document(lead=lead))
    if form.is_valid():
        loan_services.add_document(form.save(commit=False), request.user)
        messages.success(request, "Document uploaded.")
    else:
        messages.error(request, " ".join(e for errors in form.errors.values() for e in errors))
    return go(request, "lead_detail", pk)


@admin_required
@require_POST
def followup_add(request, pk):
    lead = get_object_or_404(Lead, pk=pk)
    form = FollowUpForm(request.POST)
    if not lead.assigned_to:
        messages.error(request, "Assign this lead to an employee before scheduling a follow-up.")
    elif form.is_valid():
        followup = form.save(commit=False)
        followup.lead, followup.employee = lead, lead.assigned_to
        followup.save()
        messages.success(request, "Follow-up scheduled.")
    else:
        messages.error(request, " ".join(e for errors in form.errors.values() for e in errors))
    return go(request, "lead_detail", pk)


# ---------- Employees and targets ----------
@admin_required
def employee_list(request):
    employees = User.objects.annotate(lead_count=Count("leads")).order_by("role", "first_name")
    return render(request, "portal/employees.html", {"employees": employees})


@admin_required
def employee_edit(request, pk=None):
    employee = get_object_or_404(User, pk=pk) if pk else None
    form = EmployeeForm(request.POST or None, instance=employee, current_user=request.user)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        if saved.pk == request.user.pk and form.cleaned_data.get("password"):
            update_session_auth_hash(request, saved)
        messages.success(request, f"{saved} saved.")
        return go(request, "employees")
    return _form_page(request, form, "Edit employee" if pk else "Add employee")


@admin_required
def targets(request):
    today = timezone.localdate()
    if request.method == "POST":
        value = request.POST.get("target", "")
        if value.isdigit() and 1 <= int(value) <= 1000:
            staff = active_staff()
            employee = request.POST.get("employee", "")
            if employee.isdigit():
                staff = staff.filter(pk=employee)
            staff.update(daily_target=int(value))
            messages.success(request, "Daily target updated.")
        else:
            messages.error(request, "Target must be between 1 and 1000.")
        return go(request, "targets")
    day = stats.parse_date(request.GET.get("date"), today)
    return render(request, "portal/targets.html", {
        "day": day, "rows": stats.employee_performance(day, day),
    })


# ---------- Customers, follow-ups, documents ----------
@admin_required
def customer_list(request):
    queryset = Lead.objects.filter(status__in=Lead.CUSTOMER_STATUSES).select_related("assigned_to")
    page, query = paginate(request, _filtered_leads(request, queryset.order_by("-updated_at")))
    return render(request, "portal/customers.html", {
        "page": page, "query": query,
        "statuses": [c for c in Lead.Status.choices if c[0] in Lead.CUSTOMER_STATUSES],
    })


@admin_required
def followup_list(request):
    today = timezone.localdate()
    tab = request.GET.get("tab", "due")
    queryset = FollowUp.objects.select_related("lead", "employee")
    if tab == "upcoming":
        queryset = queryset.filter(is_done=False, scheduled_at__date__gt=today)
    elif tab == "done":
        queryset = queryset.filter(is_done=True).order_by("-done_at")
    else:
        tab = "due"
        queryset = queryset.filter(is_done=False, scheduled_at__date__lte=today)
    page, query = paginate(request, queryset)
    return render(request, "portal/followups.html", {"page": page, "query": query, "tab": tab})


@admin_required
@require_POST
def followup_done(request, pk):
    FollowUp.objects.filter(pk=pk, is_done=False).update(is_done=True, done_at=timezone.now())
    messages.success(request, "Follow-up marked done.")
    return go(request, "followups")


@admin_required
def document_list(request):
    status = request.GET.get("status", "pending")
    queryset = Document.objects.select_related("lead", "uploaded_by")
    if status in Document.Status.values:
        queryset = queryset.filter(status=status)
    page, query = paginate(request, queryset)
    return render(request, "portal/documents.html", {
        "page": page, "query": query, "status": status, "statuses": Document.Status.choices,
    })


@admin_required
@require_POST
def document_review(request, pk):
    document = get_object_or_404(Document, pk=pk)
    decision = request.POST.get("decision")
    remarks = request.POST.get("remarks", "").strip()[:255]
    if decision not in (Document.Status.VERIFIED, Document.Status.REJECTED):
        messages.error(request, "Unknown action.")
    elif decision == Document.Status.REJECTED and not remarks:
        messages.error(request, "Add a reason when rejecting a document.")
    else:
        document.status, document.remarks = decision, remarks
        document.verified_by, document.verified_at = request.user, timezone.now()
        document.save()
        messages.success(request, f"{document.get_doc_type_display()} {decision}.")
    if request.POST.get("back") == "lead":
        return go(request, "lead_detail", document.lead_id)
    return go(request, "documents")


# ---------- Banks and schemes ----------
@admin_required
def bank_list(request):
    return render(request, "portal/banks.html", {
        "banks": Bank.objects.annotate(scheme_count=Count("schemes")),
        "schemes": LoanScheme.objects.select_related("bank"),
    })


def _edit(request, model, form_class, pk, label):
    instance = get_object_or_404(model, pk=pk) if pk else None
    form = form_class(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"{label} saved.")
        return go(request, "banks")
    return _form_page(request, form, f"{'Edit' if pk else 'Add'} {label.lower()}")


@admin_required
def bank_edit(request, pk=None):
    return _edit(request, Bank, BankForm, pk, "Bank")


@admin_required
def scheme_edit(request, pk=None):
    return _edit(request, LoanScheme, SchemeForm, pk, "Loan scheme")


# ---------- Applications ----------
@admin_required
def application_new(request, pk):
    lead = get_object_or_404(Lead, pk=pk)
    form = ApplicationForm(request.POST or None, instance=LoanApplication(lead=lead),
                           initial={"amount_requested": lead.amount_required})
    if request.method == "POST" and form.is_valid():
        try:
            application = loan_services.create_application(form.save(commit=False), request.user)
            messages.success(request, f"{application.number} created.")
            return go(request, "application_detail", application.pk)
        except ValidationError as error:
            form.add_error(None, error)
    return _form_page(request, form, f"New loan application: {lead.name}")


@admin_required
def application_list(request):
    queryset = LoanApplication.objects.select_related("lead__assigned_to", "scheme__bank")
    queryset = _search(queryset, request.GET.get("q", "").strip(),
                       "lead__name", "lead__phone", "bank_reference")
    if request.GET.get("status") in LoanApplication.Status.values:
        queryset = queryset.filter(status=request.GET["status"])
    page, query = paginate(request, queryset)
    return render(request, "portal/applications.html", {
        "page": page, "query": query, "statuses": LoanApplication.Status.choices,
    })


@admin_required
def application_detail(request, pk):
    application = get_object_or_404(
        LoanApplication.objects.select_related("lead__assigned_to", "scheme__bank"), pk=pk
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
                messages.success(request, "Note added.")
                return go(request, "application_detail", pk)
        else:
            status_form = StatusForm(request.POST, choices=choices)
            if status_form.is_valid():
                data = status_form.cleaned_data
                try:
                    loan_services.change_status(
                        application, data["status"], request.user,
                        data["note"], data["amount"], data["bank_reference"],
                    )
                    messages.success(request, "Application updated.")
                    return go(request, "application_detail", pk)
                except ValidationError as error:
                    status_form.add_error(None, error)
    return render(request, "portal/application_detail.html", {
        "application": application,
        "status_form": status_form if choices else None,
        "note_form": NoteForm(),
        "missing": loan_services.missing_documents(application.lead),
    })


@admin_required
def approvals(request):
    """Approval and closure desk: applications waiting for an admin decision."""
    base = LoanApplication.objects.select_related("lead", "scheme__bank")
    return render(request, "portal/approvals.html", {
        "sections": [
            ("Awaiting approval", base.filter(status="under_review")),
            ("Approved - awaiting disbursal", base.filter(status="approved")),
            ("Disbursed - ready to close", base.filter(status="disbursed")),
            ("Recently closed or rejected",
             base.filter(status__in=["closed", "rejected"]).order_by("-closed_at")[:15]),
        ]
    })


# ---------- Reports ----------
def _report_range(request):
    today = timezone.localdate()
    start = stats.parse_date(request.GET.get("from"), today - timedelta(days=6))
    end = stats.parse_date(request.GET.get("to"), today)
    if start > end:
        start, end = end, start
    return max(start, end - timedelta(days=365)), end


@admin_required
def reports(request):
    start, end = _report_range(request)
    calls = CallLog.objects.filter(called_at__date__range=(start, end))
    applications = LoanApplication.objects.filter(created_at__date__range=(start, end))
    bank_rows = (
        applications.values("scheme__bank__name")
        .annotate(total=Count("id"),
                  approved=Count("id", filter=Q(approved_at__isnull=False)),
                  amount=Sum("amount_disbursed"))
        .order_by("-total")
    )
    return render(request, "portal/reports.html", {
        "start": start, "end": end,
        "rows": stats.employee_performance(start, end),
        "outcomes": stats.count_by(calls, "outcome", CallLog.Outcome.choices),
        "app_status": stats.count_by(applications, "status", LoanApplication.Status.choices),
        "loan_types": stats.count_by(
            Lead.objects.filter(status__in=Lead.CUSTOMER_STATUSES), "loan_type", LoanType.choices),
        "banks": bank_rows,
        "trend": stats.daily_calls(14),
    })


@admin_required
def report_export(request):
    start, end = _report_range(request)
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="performance_{start}_{end}.csv"'
    writer = csv.writer(response)
    writer.writerow(["Employee", "Username", "Calls", "Target", "Achievement %", "Connected",
                     "Interested", "Loans disbursed", "Amount disbursed"])
    for r in stats.employee_performance(start, end):
        name = r["employee"].display_name
        if name.startswith(("=", "+", "-", "@")):  # stop spreadsheet formula injection
            name = "'" + name
        writer.writerow([name, r["employee"].username, r["calls"], r["target"], r["percent"],
                         r["connected"], r["interested"], r["disbursed"], r["amount"]])
    return response
