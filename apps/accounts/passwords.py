"""ACC-04 password policy: 10+ characters, at least one digit, not the email."""
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _


class PramanixPasswordValidator:
    min_length = 10

    def validate(self, password, user=None):
        errors = []
        if len(password or "") < self.min_length:
            errors.append(_("Use at least %(n)d characters.") % {"n": self.min_length})
        if not any(ch.isdigit() for ch in password or ""):
            errors.append(_("Include at least one digit."))
        email = (getattr(user, "email", "") or "").lower()
        if email and (password or "").lower() in {email, email.split("@")[0]}:
            errors.append(_("Your password cannot be your email."))
        if errors:
            raise ValidationError(errors)

    def get_help_text(self):
        return _("At least 10 characters with a digit, and not your email.")
