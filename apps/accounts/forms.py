from django import forms
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from apps.core.i18n import all_language_choices

from .models import Role, User


class LoginForm(forms.Form):
    email = forms.EmailField(label=_("Work email"), widget=forms.EmailInput(attrs={"autocomplete": "username", "autofocus": True}))
    password = forms.CharField(label=_("Password"), widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


class SetPasswordForm(forms.Form):
    new_password = forms.CharField(label=_("New password"), widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    confirm_password = forms.CharField(label=_("Confirm new password"), widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        pw, confirm = data.get("new_password"), data.get("confirm_password")
        if pw and confirm and pw != confirm:
            raise ValidationError(_("The two passwords do not match."))
        if pw:
            password_validation.validate_password(pw, self.user)
            if self.user.check_password(pw):
                raise ValidationError(_("Choose a password different from the current one."))
        return data


class ChangePasswordForm(SetPasswordForm):
    current_password = forms.CharField(label=_("Current password"), widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))
    field_order = ["current_password", "new_password", "confirm_password"]

    def clean_current_password(self):
        pw = self.cleaned_data["current_password"]
        if not self.user.check_password(pw):
            raise ValidationError(_("Your current password is not correct."))
        return pw


class ForgotPasswordForm(forms.Form):
    email = forms.EmailField(label=_("Work email"))


class InviteUserForm(forms.Form):
    name = forms.CharField(label=_("Full name"), max_length=200)
    email = forms.EmailField(label=_("Email"))
    role = forms.ChoiceField(label=_("Role"), choices=Role.choices, initial=Role.HR)

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError(_("A user with this email already exists."))
        return email


class ProfileForm(forms.ModelForm):
    preferred_language = forms.ChoiceField(label=_("Language"), required=False)

    class Meta:
        model = User
        fields = ["name", "title", "preferred_language"]
        labels = {"name": _("Full name"), "title": _("Job title")}

    def __init__(self, *args, enabled_languages=None, **kwargs):
        super().__init__(*args, **kwargs)
        choices = all_language_choices()
        if enabled_languages:
            choices = [c for c in choices if c[0] in enabled_languages]
        self.fields["preferred_language"].choices = [("", _("Organisation default"))] + choices
