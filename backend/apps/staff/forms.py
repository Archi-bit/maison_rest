from django.contrib.auth.forms import AdminUserCreationForm, UserChangeForm
from django.core.exceptions import ValidationError


EMPLOYEE_ACCOUNT_FIELDS = ("first_name", "last_name", "email")


class EmployeeAccountFormMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance._state.adding or hasattr(self.instance, "employee_profile"):
            for name in EMPLOYEE_ACCOUNT_FIELDS:
                self.fields[name].required = True

    def clean_email(self):
        email = self.cleaned_data["email"]
        if email and self._meta.model.objects.filter(email__iexact=email).exclude(
            pk=self.instance.pk
        ).exists():
            raise ValidationError("Учётная запись с таким email уже существует.")
        return email


class AccountCreationForm(EmployeeAccountFormMixin, AdminUserCreationForm):
    class Meta(AdminUserCreationForm.Meta):
        fields = ("username", *EMPLOYEE_ACCOUNT_FIELDS)


class AccountChangeForm(EmployeeAccountFormMixin, UserChangeForm):
    def clean_username(self):
        username = self.cleaned_data["username"]
        if username != self.instance.username and self._meta.model.objects.filter(
            username__iexact=username
        ).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Учётная запись с таким логином уже существует.")
        return username
