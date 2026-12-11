from django import forms
from django.utils import timezone

from accounts.models import User

from .models import CallLog, FollowUp, Lead, LoanType


def active_staff():
    return User.objects.filter(role=User.Role.STAFF, is_active=True).order_by("first_name", "username")


class LeadForm(forms.ModelForm):
    class Meta:
        model = Lead
        fields = ["name", "phone", "email", "city", "loan_type", "amount_required",
                  "monthly_income", "source", "status", "assigned_to"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assigned_to"].queryset = active_staff()

    def save(self, commit=True):
        assignment_changed = "assigned_to" in self.changed_data

        if assignment_changed:
            self.instance.assigned_at = (
                timezone.now() if self.instance.assigned_to else None
            )

        lead = super().save(commit)

        if commit and assignment_changed and lead.assigned_to_id:
            FollowUp.objects.filter(
                lead=lead,
                is_done=False
            ).update(employee=lead.assigned_to)

        return lead


class UploadForm(forms.Form):
    file = forms.FileField(
        widget=forms.FileInput(
            attrs={"accept": ".csv,.xlsx"}
        )
    )

    def clean_file(self):
        upload = self.cleaned_data["file"]

        if upload.size > 5 * 1024 * 1024:
            raise forms.ValidationError(
                "Upload a file no larger than 5 MB."
            )

        return upload


class DistributeForm(forms.Form):
    employees = forms.ModelMultipleChoiceField(queryset=None, widget=forms.CheckboxSelectMultiple)
    per_employee = forms.IntegerField(
        label="Un-called leads each employee should have", initial=100, min_value=1, max_value=500
    )
    loan_type = forms.ChoiceField(choices=[("", "Any loan type")] + LoanType.choices, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        staff = active_staff()
        self.fields["employees"].queryset = staff
        self.fields["employees"].initial = list(staff)


def _datetime_widget():
    return forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")


class CallForm(forms.Form):
    outcome = forms.ChoiceField(label="Call status", choices=CallLog.Outcome.choices)
    remarks = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), required=False)
    follow_up_at = forms.DateTimeField(label="Schedule follow-up", required=False, widget=_datetime_widget())

    def clean(self):
        data = super().clean()
        when = data.get("follow_up_at")
        if when and when < timezone.now():
            self.add_error("follow_up_at", "Choose a future date and time.")
        if data.get("outcome") == CallLog.Outcome.CALLBACK and not when and "follow_up_at" not in self.errors:
            self.add_error("follow_up_at", "Pick when to call this customer back.")
        return data


class FollowUpForm(forms.ModelForm):
    class Meta:
        model = FollowUp
        fields = ["scheduled_at", "note"]
        widgets = {"scheduled_at": _datetime_widget()}

    def clean_scheduled_at(self):
        when = self.cleaned_data["scheduled_at"]
        if when < timezone.now():
            raise forms.ValidationError("Choose a future date and time.")
        return when
