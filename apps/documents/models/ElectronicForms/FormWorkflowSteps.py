from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from apps.documents.models._base import TenantNumbered


class FormWorkflowStep(TenantNumbered):
    """Sub-module 13.15: Ordered routing & approval step blueprint for ElectronicForm submissions."""

    NUMBER_PREFIX = "DFWF"

    STEP_TYPE_CHOICES = (
        ("review", "Review"),
        ("approval", "Approval Gate"),
        ("parallel_all", "Parallel (All Approvers)"),
        ("parallel_first", "Parallel (First Responder)"),
        ("edit_enrich", "Edit / Enrich Data"),
        ("generate_document", "Generate Document"),
        ("notify_only", "Notify Only (Config)"),
        ("route_to_bpm", "Route to BPM Process"),
        ("signature_gate", "Signature Gate"),
    )

    ASSIGNMENT_MODE_CHOICES = (
        ("specific_user", "Specific User"),
        ("role_pool", "Role Pool"),
        ("org_unit", "Department / Org Unit"),
        ("form_submitter_manager", "Submitter Manager"),
        ("field_email_value", "Email From Form Field"),
    )

    ON_APPROVE_ACTION_CHOICES = (
        ("next_step", "Advance to Next Step"),
        ("jump_to_step", "Jump to Step Order"),
        ("complete", "Complete / Approve"),
        ("generate_document", "Generate Document & Complete"),
        ("launch_process", "Launch BPM Process"),
    )

    ON_REJECT_ACTION_CHOICES = (
        ("reject_final", "Reject (Final)"),
        ("return_to_submitter", "Return to Submitter"),
        ("return_to_step", "Return to Step Order"),
        ("escalate", "Escalate"),
    )

    STEP_TYPE_CSS = {
        "review": "badge-info",
        "approval": "badge-amber",
        "parallel_all": "badge-amber",
        "parallel_first": "badge-amber",
        "edit_enrich": "badge-info",
        "generate_document": "badge-green",
        "notify_only": "badge-slate",
        "route_to_bpm": "badge-info",
        "signature_gate": "badge-red",
    }

    ASSIGNMENT_MODE_CSS = {
        "specific_user": "badge-info",
        "role_pool": "badge-slate",
        "org_unit": "badge-info",
        "form_submitter_manager": "badge-amber",
        "field_email_value": "badge-muted",
    }

    form = models.ForeignKey(
        "documents.ElectronicForm",
        on_delete=models.CASCADE,
        related_name="workflow_steps",
    )
    step_order = models.PositiveIntegerField(default=10)
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    step_type = models.CharField(
        max_length=24,
        choices=STEP_TYPE_CHOICES,
        default="approval",
        db_index=True,
    )
    assignment_mode = models.CharField(
        max_length=28,
        choices=ASSIGNMENT_MODE_CHOICES,
        default="specific_user",
        db_index=True,
    )
    assignee_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_form_workflow_steps",
    )
    assignee_role = models.ForeignKey(
        "accounts.Role",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_form_workflow_steps",
    )
    assignee_org_unit = models.ForeignKey(
        "core.OrgUnit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_form_workflow_steps",
    )
    assignee_field_key = models.CharField(max_length=80, blank=True)
    condition_json = models.JSONField(default=dict, blank=True)

    on_approve_action = models.CharField(
        max_length=24,
        choices=ON_APPROVE_ACTION_CHOICES,
        default="next_step",
    )
    on_approve_target_step = models.PositiveIntegerField(null=True, blank=True)
    on_reject_action = models.CharField(
        max_length=24,
        choices=ON_REJECT_ACTION_CHOICES,
        default="reject_final",
    )
    on_reject_target_step = models.PositiveIntegerField(null=True, blank=True)

    sla_hours = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text="Evaluated on read only; no background SLA escalation daemon exists.",
    )
    escalation_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="escalated_form_workflow_steps",
    )
    escalation_role = models.ForeignKey(
        "accounts.Role",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="escalated_form_workflow_steps",
    )
    notification_template = models.ForeignKey(
        "core.NotificationTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="form_workflow_steps",
    )
    notification_rule = models.ForeignKey(
        "core.NotificationRule",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="form_workflow_steps",
    )
    notify_submitter_on_enter = models.BooleanField(default=False)
    notify_submitter_on_complete = models.BooleanField(default=False)
    is_required = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["form", "step_order", "id"]
        verbose_name = "Form Workflow Step"
        verbose_name_plural = "Form Workflow Steps"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_dfwf_ten_num_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "form", "step_order"], name="doc_dfwf_tnt_frm_ord_idx"),
            models.Index(fields=["tenant", "is_active"], name="doc_dfwf_tnt_act_idx"),
            models.Index(fields=["tenant", "step_type"], name="doc_dfwf_tnt_typ_idx"),
            models.Index(fields=["tenant", "assignment_mode"], name="doc_dfwf_tnt_asg_idx"),
        ]

    def __str__(self):
        return f"{self.number} - #{self.step_order} {self.name}"

    @property
    def step_type_badge(self):
        return self.STEP_TYPE_CSS.get(self.step_type, "badge-slate")

    @property
    def assignment_mode_badge(self):
        return self.ASSIGNMENT_MODE_CSS.get(self.assignment_mode, "badge-slate")

    @property
    def assignee_display(self):
        if self.assignment_mode == "specific_user" and self.assignee_user_id:
            return self.assignee_user.get_full_name() or self.assignee_user.username
        if self.assignment_mode == "role_pool" and self.assignee_role_id:
            return self.assignee_role.name
        if self.assignment_mode == "org_unit" and self.assignee_org_unit_id:
            return self.assignee_org_unit.name
        if self.assignment_mode == "field_email_value":
            return f"Field: {self.assignee_field_key}" if self.assignee_field_key else "—"
        if self.assignment_mode == "form_submitter_manager":
            return "Submitter Manager"
        return "—"

    def clean(self):
        super().clean()
        errors = {}
        if self.assignment_mode == "specific_user" and not self.assignee_user_id:
            errors["assignee_user"] = "Select a user for Specific User assignment."
        elif self.assignment_mode == "role_pool" and not self.assignee_role_id:
            errors["assignee_role"] = "Select a role for Role Pool assignment."
        elif self.assignment_mode == "org_unit" and not self.assignee_org_unit_id:
            errors["assignee_org_unit"] = "Select a department for Org Unit assignment."
        elif self.assignment_mode == "field_email_value" and not (self.assignee_field_key or "").strip():
            errors["assignee_field_key"] = "Enter the form field key holding the approver email."

        if self.on_approve_action == "jump_to_step" and not self.on_approve_target_step:
            errors["on_approve_target_step"] = "Specify the target step order when jumping on approve."
        if self.on_reject_action == "return_to_step" and not self.on_reject_target_step:
            errors["on_reject_target_step"] = "Specify the target step order when returning on reject."

        if self.tenant_id:
            fk_checks = (
                ("form", self.form_id, self.form if self.form_id else None),
                ("assignee_user", self.assignee_user_id, self.assignee_user if self.assignee_user_id else None),
                ("assignee_role", self.assignee_role_id, self.assignee_role if self.assignee_role_id else None),
                ("assignee_org_unit", self.assignee_org_unit_id, self.assignee_org_unit if self.assignee_org_unit_id else None),
                ("escalation_user", self.escalation_user_id, self.escalation_user if self.escalation_user_id else None),
                ("escalation_role", self.escalation_role_id, self.escalation_role if self.escalation_role_id else None),
                ("notification_template", self.notification_template_id, self.notification_template if self.notification_template_id else None),
                ("notification_rule", self.notification_rule_id, self.notification_rule if self.notification_rule_id else None),
            )
            for fname, fid, rel in fk_checks:
                if fid and rel is not None and getattr(rel, "tenant_id", None) != self.tenant_id:
                    errors[fname] = "Selected record must belong to the same workspace."
        if errors:
            raise ValidationError(errors)
