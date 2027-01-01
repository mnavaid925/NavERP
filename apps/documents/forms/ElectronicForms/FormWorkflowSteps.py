import json

from django import forms
from django.contrib.auth import get_user_model

from apps.accounts.models import Role
from apps.core.models.Notification import NotificationRule, NotificationTemplate
from apps.core.models.OrgUnit import OrgUnit
from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm
from apps.documents.models.ElectronicForms.FormWorkflowSteps import FormWorkflowStep

User = get_user_model()


class FormWorkflowStepForm(TenantUniqueMixin, TenantModelForm):
    """ModelForm for FormWorkflowStep with assignment-mode and jump/return target guards."""

    class Meta:
        model = FormWorkflowStep
        fields = [
            "form",
            "step_order",
            "name",
            "description",
            "step_type",
            "assignment_mode",
            "assignee_user",
            "assignee_role",
            "assignee_org_unit",
            "assignee_field_key",
            "condition_json",
            "on_approve_action",
            "on_approve_target_step",
            "on_reject_action",
            "on_reject_target_step",
            "sla_hours",
            "escalation_user",
            "escalation_role",
            "notification_template",
            "notification_rule",
            "notify_submitter_on_enter",
            "notify_submitter_on_complete",
            "is_required",
            "is_active",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3, "class": "form-textarea w-full"}),
            "condition_json": forms.Textarea(attrs={"rows": 3, "class": "form-textarea w-full font-mono text-xs"}),
        }

    FK_FIELDS = (
        "form",
        "assignee_user",
        "assignee_role",
        "assignee_org_unit",
        "escalation_user",
        "escalation_role",
        "notification_template",
        "notification_rule",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tenant = getattr(self, "tenant", None)
        user_qs = User.objects.filter(tenant=tenant).order_by("username")
        role_qs = Role.objects.filter(tenant=tenant).order_by("name")
        self.fields["form"].queryset = ElectronicForm.objects.filter(tenant=tenant).only("id", "number", "title", "version_number").order_by("title")
        self.fields["assignee_user"].queryset = user_qs
        self.fields["escalation_user"].queryset = user_qs
        self.fields["assignee_role"].queryset = role_qs
        self.fields["escalation_role"].queryset = role_qs
        self.fields["assignee_org_unit"].queryset = OrgUnit.objects.filter(tenant=tenant).order_by("name")
        self.fields["notification_template"].queryset = NotificationTemplate.objects.filter(tenant=tenant).order_by("name")
        self.fields["notification_rule"].queryset = (
            NotificationRule.objects.filter(tenant=tenant).select_related("channel").order_by("name")
        )

        for fname, field in self.fields.items():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.Textarea)):
                cls = field.widget.attrs.get("class", "")
                if isinstance(field.widget, forms.Select):
                    field.widget.attrs["class"] = (cls + " form-select w-full").strip()
                elif "form-input" not in cls:
                    field.widget.attrs["class"] = (cls + " form-input w-full").strip()

    def clean_condition_json(self):
        raw = self.cleaned_data.get("condition_json")
        if raw in (None, ""):
            return {}
        if isinstance(raw, dict):
            return raw
        if not isinstance(raw, str):
            raise forms.ValidationError("Condition JSON must be a JSON object.")
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise forms.ValidationError(f"Invalid JSON: {exc}")
        if not isinstance(parsed, dict):
            raise forms.ValidationError("Condition JSON must be a JSON object.")
        return parsed

    def clean(self):
        cleaned = super().clean()
        reject_foreign(self, cleaned, self.FK_FIELDS)

        mode = cleaned.get("assignment_mode")
        if mode == "specific_user" and not cleaned.get("assignee_user"):
            self.add_error("assignee_user", "Select a user for Specific User assignment.")
        elif mode == "role_pool" and not cleaned.get("assignee_role"):
            self.add_error("assignee_role", "Select a role for Role Pool assignment.")
        elif mode == "org_unit" and not cleaned.get("assignee_org_unit"):
            self.add_error("assignee_org_unit", "Select a department for Org Unit assignment.")
        elif mode == "field_email_value" and not (cleaned.get("assignee_field_key") or "").strip():
            self.add_error("assignee_field_key", "Enter the form field key holding the approver email.")

        if cleaned.get("on_approve_action") == "jump_to_step" and not cleaned.get("on_approve_target_step"):
            self.add_error("on_approve_target_step", "Specify the target step order when jumping on approve.")
        if cleaned.get("on_reject_action") == "return_to_step" and not cleaned.get("on_reject_target_step"):
            self.add_error("on_reject_target_step", "Specify the target step order when returning on reject.")
        return cleaned
