from django import forms
from django.contrib.auth.password_validation import validate_password

from accounts.models import User


class EmployeeForm(forms.ModelForm):
    password = forms.CharField(
        widget=forms.PasswordInput, required=False,
        help_text="Required for new employees. Leave blank to keep the current password.",
    )

    class Meta:
        model = User
        fields = ["first_name", "last_name", "username", "email", "phone",
                  "role", "daily_target", "is_active"]
        labels = {"is_active": "Account active (can sign in)", "role": "Access role"}

    def __init__(self, *args, current_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_user = current_user
        self.fields["first_name"].required = True

    def clean(self):
        data = super().clean()
        password = data.get("password")
        if not self.instance.pk and not password:
            self.add_error("password", "Set a password for the new employee.")
        elif password:
            try:
                validate_password(password, self.instance)
            except forms.ValidationError as error:
                self.add_error("password", error)
        editing_self = self.current_user and self.instance.pk == self.current_user.pk
        if editing_self and (not data.get("is_active") or data.get("role") != User.Role.ADMIN):
            raise forms.ValidationError("You cannot deactivate or demote your own account.")
        return data

    def save(self, commit=True):
        user = super().save(commit=False)
        if self.cleaned_data.get("password"):
            user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
        return user
