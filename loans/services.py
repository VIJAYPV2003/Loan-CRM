"""Loan workflow: who may move an application from which status to which."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from leads.models import Lead

from .models import ApplicationUpdate, Document, LoanApplication

S = LoanApplication.Status

TRANSITIONS = {
    S.DRAFT: [S.SUBMITTED, S.REJECTED],
    S.SUBMITTED: [S.UNDER_REVIEW, S.REJECTED],
    S.UNDER_REVIEW: [S.APPROVED, S.REJECTED],
    S.APPROVED: [S.DISBURSED, S.REJECTED],
    S.DISBURSED: [S.CLOSED],
    S.CLOSED: [],
    S.REJECTED: [],
}
# Approval, disbursal, rejection and closure are reserved for admins.
STAFF_ALLOWED = [S.SUBMITTED, S.UNDER_REVIEW]


def allowed_transitions(application, user):
    options = TRANSITIONS[application.status]
    if not user.is_admin_role:
        options = [s for s in options if s in STAFF_ALLOWED]
    return [(s.value, s.label) for s in options]


def missing_documents(lead):
    verified = set(
        lead.documents.filter(status=Document.Status.VERIFIED).values_list("doc_type", flat=True)
    )
    return [t.label for t in Document.REQUIRED if t not in verified]


@transaction.atomic
def create_application(application, user):
    lead = Lead.objects.select_for_update().get(
        pk=application.lead_id
    )
    scheme = application.scheme

    if scheme.loan_type != lead.loan_type:
        raise ValidationError(
            "Select a scheme matching the customer's loan type."
        )

    if not scheme.is_active or not scheme.bank.is_active:
        raise ValidationError(
            "The selected scheme or bank is inactive."
        )

    if not scheme.min_amount <= application.amount_requested <= scheme.max_amount:
        raise ValidationError(
            "Requested amount is outside the scheme limits."
        )

    if not 1 <= application.tenure_months <= scheme.max_tenure_months:
        raise ValidationError("Invalid loan tenure.")

    if lead.applications.filter(
        status__in=LoanApplication.OPEN_STATUSES
    ).exists():
        raise ValidationError(
            "This customer already has an open loan application."
        )

    application.created_by = user
    application.save()

    ApplicationUpdate.objects.create(
        application=application,
        status=application.status,
        note="Application created",
        user=user
    )

    lead.status = Lead.Status.APPLICATION
    lead.save(update_fields=["status", "updated_at"])

    return application


@transaction.atomic
def change_status(application, new_status, user, note="", amount=None, bank_reference=""):
    application = LoanApplication.objects.select_for_update().get(pk=application.pk)
    if new_status not in dict(allowed_transitions(application, user)):
        raise ValidationError("That status change is not allowed.")

    now = timezone.now()
    if new_status == S.SUBMITTED:
        missing = missing_documents(application.lead)
        if missing:
            raise ValidationError("Verify these documents first: " + ", ".join(missing))
    elif new_status == S.APPROVED:
        if amount is None or amount <= 0:
            raise ValidationError(
                "Enter a valid approved amount."
            )

        if amount > application.amount_requested:
            raise ValidationError(
                "Approved amount cannot exceed the requested amount."
            )

        if not application.scheme.min_amount <= amount <= application.scheme.max_amount:
            raise ValidationError(
                "Approved amount must be within the scheme limits."
            )

        application.amount_approved = amount
        application.approved_at = now
    elif new_status == S.DISBURSED:
        if amount is None:
            amount = application.amount_approved

        if amount is None or amount <= 0:
            raise ValidationError(
                "Enter a valid disbursal amount."
            )

        if application.amount_approved is None:
            raise ValidationError(
                "The loan must be approved first."
            )

        if amount > application.amount_approved:
            raise ValidationError(
                "Disbursed amount cannot exceed the approved amount."
            )

        application.amount_disbursed = amount
        application.disbursed_at = now
    elif new_status == S.REJECTED and not note:
        raise ValidationError("Add a note explaining the rejection.")

    if new_status in (S.CLOSED, S.REJECTED):
        application.closed_at = now
    if bank_reference:
        application.bank_reference = bank_reference
    application.status = new_status
    application.save()
    ApplicationUpdate.objects.create(application=application, status=new_status, note=note, user=user)

    lead = application.lead
    if new_status == S.DISBURSED:
        lead.status = Lead.Status.CONVERTED
    elif new_status == S.REJECTED:
        lead.status = Lead.Status.INTERESTED  # may be tried with another bank
    lead.save(update_fields=["status", "updated_at"])
    return application


def add_document(document, user):
    document.uploaded_by = user
    document.save()
    lead = document.lead
    if lead.status in (Lead.Status.NEW, Lead.Status.CONTACTED, Lead.Status.FOLLOW_UP, Lead.Status.INTERESTED):
        lead.status = Lead.Status.DOCUMENTS
        lead.save(update_fields=["status", "updated_at"])
    return document
