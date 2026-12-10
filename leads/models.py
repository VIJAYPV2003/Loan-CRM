from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone

phone_validator = RegexValidator(r"^[6-9]\d{9}$", "Enter a valid 10-digit Indian mobile number.")


class LoanType(models.TextChoices):
    PERSONAL = "personal", "Personal Loan"
    HOME = "home", "Home Loan"
    BUSINESS = "business", "Business Loan"
    CAR = "car", "Car Loan"
    EDUCATION = "education", "Education Loan"
    PROPERTY = "property", "Loan Against Property"


class Lead(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "New"
        CONTACTED = "contacted", "Attempted / Retry"
        FOLLOW_UP = "follow_up", "Call Back"
        INTERESTED = "interested", "Interested"
        DOCUMENTS = "documents", "Collecting Documents"
        APPLICATION = "application", "In Application"
        CONVERTED = "converted", "Loan Disbursed"
        NOT_INTERESTED = "not_interested", "Not Interested"
        INVALID = "invalid", "Invalid Number"

    # Statuses that make a lead an active "customer".
    CUSTOMER_STATUSES = ["interested", "documents", "application", "converted"]

    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=10, unique=True, validators=[phone_validator])
    email = models.EmailField(blank=True)
    city = models.CharField(max_length=60, blank=True)
    loan_type = models.CharField(max_length=20, choices=LoanType.choices, default=LoanType.PERSONAL)
    amount_required = models.PositiveBigIntegerField(null=True, blank=True)
    monthly_income = models.PositiveIntegerField(null=True, blank=True)
    source = models.CharField(max_length=60, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW, db_index=True)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="leads",
    )
    assigned_at = models.DateTimeField(null=True, blank=True)
    last_called_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.name} ({self.phone})"


class CallLog(models.Model):
    class Outcome(models.TextChoices):
        INTERESTED = "interested", "Connected - Interested"
        NOT_INTERESTED = "not_interested", "Connected - Not Interested"
        CALLBACK = "callback", "Connected - Call Back Later"
        NO_ANSWER = "no_answer", "No Answer"
        BUSY = "busy", "Busy"
        SWITCHED_OFF = "switched_off", "Switched Off"
        WRONG_NUMBER = "wrong_number", "Wrong Number"

    CONNECTED = ["interested", "not_interested", "callback"]

    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name="calls")
    employee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="calls")
    outcome = models.CharField(max_length=20, choices=Outcome.choices)
    remarks = models.TextField(blank=True)
    called_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-called_at", "-id"]


class FollowUp(models.Model):
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name="followups")
    employee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="followups")
    scheduled_at = models.DateTimeField(db_index=True)
    note = models.CharField(max_length=255, blank=True)
    is_done = models.BooleanField(default=False)
    done_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["is_done", "scheduled_at"]

    @property
    def is_overdue(self):
        return not self.is_done and self.scheduled_at < timezone.now()
