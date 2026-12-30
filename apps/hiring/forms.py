"""Forms for JDs and candidates. Files are validated server-side (PRD 8.7) before any AI call."""
from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy as _

from . import services
from .models import EmploymentType, JdStatus, JobDescription


class JdForm(forms.ModelForm):
    source_file = forms.FileField(
        label=_("Or upload a file"), required=False,
        help_text=_("PDF, DOCX or TXT up to 5 MB. Scanned images are not supported."),
        widget=forms.ClearableFileInput(attrs={"accept": ".pdf,.docx,.txt"}),
    )

    class Meta:
        model = JobDescription
        fields = ["title", "department", "location", "employment_type", "experience_min", "experience_max",
                  "description_text"]
        labels = {
            "title": _("Job title"), "department": _("Department"), "location": _("Location"),
            "employment_type": _("Employment type"), "experience_min": _("Min experience (years)"),
            "experience_max": _("Max experience (years)"), "description_text": _("Job description"),
        }
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": _("e.g. Senior Backend Engineer"), "autofocus": True}),
            "description_text": forms.Textarea(attrs={"rows": 12, "placeholder": _("Paste the job description here…")}),
            "experience_min": forms.NumberInput(attrs={"step": "0.5", "min": "0", "max": "50"}),
            "experience_max": forms.NumberInput(attrs={"step": "0.5", "min": "0", "max": "50"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["employment_type"].choices = [(v, _(label)) for v, label in EmploymentType.choices]
        self.fields["description_text"].required = False
        self.upload = None  # (name, bytes) after clean

    def clean_source_file(self):
        f = self.cleaned_data.get("source_file")
        if not f:
            return None
        services.validate_upload(f.name, f.size, services.JD_EXTS)
        data = f.read()
        text = services.extract(f.name, data)
        self.upload = (f.name, data)
        self.extracted_text = text
        return f

    def clean(self):
        cleaned = super().clean()
        if self.upload:
            cleaned["description_text"] = self.extracted_text
        if not (cleaned.get("description_text") or "").strip():
            self.add_error("description_text", _("Paste the job description or upload a file."))
        lo, hi = cleaned.get("experience_min"), cleaned.get("experience_max")
        if lo is not None and lo < 0:
            self.add_error("experience_min", _("Experience cannot be negative."))
        if lo is not None and hi is not None and lo > hi:
            self.add_error("experience_max", _("Max experience must be at least the minimum."))
        return cleaned


class CandidateForm(forms.Form):
    name = forms.CharField(label=_("Full name"), max_length=200,
                           widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "off"}))
    email = forms.EmailField(label=_("Email"), max_length=254)
    phone = forms.CharField(label=_("Phone"), max_length=40, required=False)
    jd = forms.ModelChoiceField(label=_("Job description"), queryset=JobDescription.objects.none(), required=False,
                                empty_label=_("No JD (skill-based assessment)"))
    resume = forms.FileField(label=_("Resume"), required=False,
                             help_text=_("PDF or DOCX up to 5 MB."),
                             widget=forms.ClearableFileInput(attrs={"accept": ".pdf,.docx"}))
    experience = forms.DecimalField(label=_("Total experience (years)"), required=False, min_value=0, max_value=60,
                                    decimal_places=1, help_text=_("Required when there is no resume."),
                                    widget=forms.NumberInput(attrs={"step": "0.5"}))

    def __init__(self, *args, fixed_jd=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fixed_jd = fixed_jd
        if fixed_jd is not None:
            del self.fields["jd"]
        else:
            self.fields["jd"].queryset = JobDescription.objects.exclude(status=JdStatus.CLOSED).order_by("title")
        self.resume_payload = None
        self.existing = None

    def clean_resume(self):
        f = self.cleaned_data.get("resume")
        if not f:
            return None
        services.validate_upload(f.name, f.size, services.RESUME_EXTS)
        data = f.read()
        self.resume_payload = (f.name, data, services.extract(f.name, data))
        return f

    def clean(self):
        cleaned = super().clean()
        email = cleaned.get("email")
        if email:
            self.existing = services.find_existing(email)
        has_info = self.existing is not None and (self.existing.resume_path or
                                                  self.existing.total_experience_years is not None)
        if not self.resume_payload and cleaned.get("experience") is None and not has_info \
                and "resume" not in self.errors:
            self.add_error("experience", _("Enter total experience or upload a resume."))
        return cleaned


class CandidateEditForm(forms.Form):
    name = forms.CharField(label=_("Full name"), max_length=200)
    phone = forms.CharField(label=_("Phone"), max_length=40, required=False)
    location = forms.CharField(label=_("Location"), max_length=120, required=False)
    current_title = forms.CharField(label=_("Current title"), max_length=200, required=False)
    total_experience_years = forms.DecimalField(label=_("Total experience (years)"), required=False, min_value=0,
                                                max_value=60, decimal_places=1,
                                                widget=forms.NumberInput(attrs={"step": "0.5"}))
