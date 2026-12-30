from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.i18n import language_name, org_language_policy

from .models import AssessmentProctoring, DifficultyProfile
from .services import MAX_DURATION, MAX_PASS, MAX_VALIDITY_H, MIN_DURATION, MIN_PASS, MIN_VALIDITY_H

PROFILE_CHOICES = [
    (DifficultyProfile.JUNIOR, _("Junior")),
    (DifficultyProfile.MID, _("Mid")),
    (DifficultyProfile.SENIOR, _("Senior")),
    (DifficultyProfile.CUSTOM, _("Custom")),
]


class SetupForm(forms.Form):
    """AIG-02 scalar fields. The skills table is parsed separately (services.parse_skill_rows)."""

    title = forms.CharField(label=_("Title"), max_length=300)
    language = forms.ChoiceField(label=_("Question language"))
    difficulty_profile = forms.ChoiceField(label=_("Difficulty profile"), choices=PROFILE_CHOICES)
    mix_easy = forms.IntegerField(label=_("Easy %"), min_value=0, max_value=100, required=False)
    mix_medium = forms.IntegerField(label=_("Medium %"), min_value=0, max_value=100, required=False)
    mix_hard = forms.IntegerField(label=_("Hard %"), min_value=0, max_value=100, required=False)
    duration_min = forms.IntegerField(label=_("Duration (minutes)"), min_value=MIN_DURATION, max_value=MAX_DURATION)
    pass_threshold = forms.IntegerField(label=_("Pass threshold (%)"), min_value=MIN_PASS, max_value=MAX_PASS)
    negative_marking = forms.BooleanField(label=_("Negative marking (−25% per wrong answer)"), required=False)
    bank_mix_pct = forms.IntegerField(label=_("Questions from the bank (%)"), min_value=0, max_value=100)
    ai_instruction = forms.CharField(
        label=_("Instruction to the AI"), required=False, max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": _("e.g. Focus on async programming and testing.")}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        default, enabled = org_language_policy()
        self.fields["language"].choices = [(c, language_name(c)) for c in enabled]
        self.fields["language"].initial = default

    def clean(self):
        data = super().clean()
        if data.get("difficulty_profile") == DifficultyProfile.CUSTOM:
            parts = [data.get("mix_easy"), data.get("mix_medium"), data.get("mix_hard")]
            if any(p is None for p in parts) or sum(parts) != 100:
                raise forms.ValidationError(_("Easy, medium and hard must add up to 100%."))
            data["mix"] = {"easy": parts[0], "medium": parts[1], "hard": parts[2]}
        return data


class ProctoringForm(forms.ModelForm):
    """S45 / PRC-01: layer toggles and settings."""

    max_focus_events = forms.IntegerField(label=_("Focus events before auto-submit"), min_value=1, max_value=10)
    snapshot_interval_sec = forms.IntegerField(label=_("Snapshot every (seconds)"), min_value=30, max_value=60)

    class Meta:
        model = AssessmentProctoring
        fields = ["layer1_enabled", "max_focus_events", "block_copy_paste", "detect_second_monitor",
                  "layer2_enabled", "snapshot_interval_sec", "face_detection", "mic_check", "layer3_enabled",
                  "layer4_enabled", "shuffle", "per_question_timer", "no_back_navigation"]
        labels = {
            "layer1_enabled": _("Layer 1 · Browser lock"),
            "block_copy_paste": _("Block copy, paste and right-click"),
            "detect_second_monitor": _("Detect a second monitor"),
            "layer2_enabled": _("Layer 2 · Webcam"),
            "face_detection": _("Face detection"),
            "mic_check": _("Microphone level check"),
            "layer3_enabled": _("Layer 3 · Screen share"),
            "layer4_enabled": _("Layer 4 · Test design"),
            "shuffle": _("Shuffle questions and options"),
            "per_question_timer": _("Per-question timer"),
            "no_back_navigation": _("No going back"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for n in (1, 2, 3, 4):
            self.fields[f"layer{n}_enabled"].widget.attrs["data-layer-toggle"] = "1"


VALIDITY_CHOICES = [
    (24, _("24 hours")), (48, _("2 days")), (72, _("3 days")), (96, _("4 days")), (120, _("5 days")),
    (168, _("7 days")), (240, _("10 days")), (336, _("14 days")),
]


class SendForm(forms.Form):
    validity_hours = forms.IntegerField(label=_("Link valid for"), min_value=MIN_VALIDITY_H, max_value=MAX_VALIDITY_H)
    message = forms.CharField(label=_("Message to the candidate"), required=False, max_length=1000,
                              widget=forms.Textarea(attrs={"rows": 3}))


class ReissueForm(forms.Form):
    reason = forms.CharField(label=_("Reason"), max_length=500,
                             widget=forms.Textarea(attrs={"rows": 2}))
