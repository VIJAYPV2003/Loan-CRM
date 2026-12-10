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
        low, high = data.get("min_amount"), data.get("max_amount")
        if low is not None and high is not None and low > high:
            self.add_error("max_amount", "Must be at least the minimum amount.")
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
        self.fields["scheme"].queryset = LoanScheme.objects.filter(
            is_active=True, bank__is_active=True
        ).select_related("bank")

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
