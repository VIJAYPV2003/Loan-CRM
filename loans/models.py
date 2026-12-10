from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models

from leads.models import Lead, LoanType


class Bank(models.Model):
    name = models.CharField(max_length=100, unique=True)
    contact_person = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=15, blank=True)
    email = models.EmailField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class LoanScheme(models.Model):
    bank = models.ForeignKey(Bank, on_delete=models.PROTECT, related_name="schemes")
    name = models.CharField(max_length=100)
    loan_type = models.CharField(max_length=20, choices=LoanType.choices)
    interest_rate = models.DecimalField("Interest rate (% p.a.)", max_digits=5, decimal_places=2)
    min_amount = models.PositiveBigIntegerField()
    max_amount = models.PositiveBigIntegerField()
    max_tenure_months = models.PositiveIntegerField()
    processing_fee_percent = models.DecimalField(max_digits=4, decimal_places=2, default=0)
    eligibility = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["loan_type", "interest_rate"]

    def __str__(self):
        return f"{self.bank.name} - {self.name} ({self.interest_rate}%)"


class Document(models.Model):
    class Type(models.TextChoices):
        AADHAAR = "aadhaar", "Aadhaar Card"
        PAN = "pan", "PAN Card"
        INCOME = "income", "Income Proof / Salary Slip"
        BANK_STATEMENT = "bank_statement", "Bank Statement (6 months)"
        ADDRESS = "address", "Address Proof"
        PHOTO = "photo", "Passport Photo"
        PROPERTY = "property", "Property Papers"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending Verification"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"

    # Must all be verified before a file can go to the bank.
    REQUIRED = [Type.AADHAAR, Type.PAN, Type.INCOME, Type.BANK_STATEMENT]

    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name="documents")
    doc_type = models.CharField("Document type", max_length=20, choices=Type.choices)
    file = models.FileField(
        upload_to="documents/%Y/%m/",
        validators=[FileExtensionValidator(["pdf", "jpg", "jpeg", "png"])],
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    remarks = models.CharField(max_length=255, blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-uploaded_at", "-id"]


class LoanApplication(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft - Collecting Documents"
        SUBMITTED = "submitted", "Submitted to Bank"
        UNDER_REVIEW = "under_review", "Under Bank Review"
        APPROVED = "approved", "Approved"
        DISBURSED = "disbursed", "Disbursed"
        CLOSED = "closed", "Closed"
        REJECTED = "rejected", "Rejected"

    OPEN_STATUSES = ["draft", "submitted", "under_review", "approved", "disbursed"]

    lead = models.ForeignKey(Lead, on_delete=models.PROTECT, related_name="applications")
    scheme = models.ForeignKey(LoanScheme, on_delete=models.PROTECT, related_name="applications")
    amount_requested = models.PositiveBigIntegerField()
    tenure_months = models.PositiveIntegerField()
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.DRAFT, db_index=True)
    bank_reference = models.CharField(max_length=60, blank=True)
    amount_approved = models.PositiveBigIntegerField(null=True, blank=True)
    amount_disbursed = models.PositiveBigIntegerField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    disbursed_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-id"]

    @property
    def number(self):
        return f"LA-{self.pk:05d}"


class ApplicationUpdate(models.Model):
    """History trail: every status change and follow-up note on an application."""

    application = models.ForeignKey(LoanApplication, on_delete=models.CASCADE, related_name="updates")
    status = models.CharField(max_length=15, choices=LoanApplication.Status.choices)
    note = models.CharField(max_length=255, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
