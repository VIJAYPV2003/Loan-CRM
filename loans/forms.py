from django import forms

from .models import Bank, Document, LoanApplication, LoanScheme

MAX_UPLOAD_MB = 5


class BankForm(forms.ModelForm):
    class Meta:
        model = Bank
        fields = ["name", "contact_person", "phone", "email", "is_active"]


class SchemeForm(forms.ModelForm):
    class Meta:
        model = LoanScheme
        fields = ["bank", "name", "loan_type", "interest_rate", "min_amount", "max_amount",
                  "max_tenure_months", "processing_fee_percent", "eligibility", "is_active"]
        widgets = {"eligibility": forms.Textarea(attrs={"rows": 3})}

    def clean(self):
        data = super().clean()

        low = data.get("min_amount")
        high = data.get("max_amount")
        interest = data.get("interest_rate")
        fee = data.get("processing_fee_percent")
        tenure = data.get("max_tenure_months")

        if low is not None and low <= 0:
            self.add_error(
                "min_amount", "Minimum amount must be positive."
            )

        if high is not None and high <= 0:
            self.add_error(
                "max_amount", "Maximum amount must be positive."
            )

        if low is not None and high is not None and low > high:
            self.add_error(
                "max_amount", "Must be at least the minimum amount."
            )

        if interest is not None and not 0 <= interest <= 100:
            self.add_error(
                "interest_rate", "Enter a valid interest rate."
            )

        if fee is not None and not 0 <= fee <= 100:
            self.add_error(
                "processing_fee_percent", "Enter a valid processing fee."
            )

        if tenure is not None and tenure < 1:
            self.add_error(
                "max_tenure_months", "Tenure must be at least one month."
            )

        return data


class DocumentForm(forms.ModelForm):
    class Meta:
        model = Document
        fields = ["doc_type", "file"]
        widgets = {"file": forms.FileInput(attrs={"accept": ".pdf,.jpg,.jpeg,.png"})}

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > MAX_UPLOAD_MB * 1024 * 1024:
            raise forms.ValidationError(f"File must be under {MAX_UPLOAD_MB} MB.")
        return upload


class ApplicationForm(forms.ModelForm):
    class Meta:
        model = LoanApplication
        fields = ["scheme", "amount_requested", "tenure_months"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        schemes = LoanScheme.objects.filter(
            is_active=True,
            bank__is_active=True
        ).select_related("bank")

        if self.instance.lead_id:
            schemes = schemes.filter(
                loan_type=self.instance.lead.loan_type
            )

        self.fields["scheme"].queryset = schemes

    def clean(self):
        data = super().clean()
        scheme = data.get("scheme")
        amount, tenure = data.get("amount_requested"), data.get("tenure_months")
        if scheme and amount is not None and not scheme.min_amount <= amount <= scheme.max_amount:
            self.add_error("amount_requested",
                           f"This scheme allows Rs {scheme.min_amount:,} to Rs {scheme.max_amount:,}.")
        if scheme and tenure is not None and not 1 <= tenure <= scheme.max_tenure_months:
            self.add_error("tenure_months", f"Enter 1 to {scheme.max_tenure_months} months.")
        return data


class StatusForm(forms.Form):
    status = forms.ChoiceField(label="Move to", choices=[])
    amount = forms.IntegerField(label="Approved / disbursed amount", required=False, min_value=1)
    bank_reference = forms.CharField(label="Bank reference no.", required=False, max_length=60)
    note = forms.CharField(required=False, max_length=255)

    def __init__(self, *args, choices=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = choices


class NoteForm(forms.Form):
    note = forms.CharField(label="Follow-up note", max_length=255)
