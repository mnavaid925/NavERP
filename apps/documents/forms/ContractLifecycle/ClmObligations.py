from django import forms
from django.db.models import Q

from apps.accounting.models import Currency
from apps.accounts.models import Role, User
from apps.core.models import OrgUnit
from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.forms.ContractLifecycle.ClmContracts import _set_capped_choices
from apps.documents.models.CollaborationSharing.DocumentTasks import DocumentTask
from apps.documents.models.ContractLifecycle.ClmClauses import ClmClause
from apps.documents.models.ContractLifecycle.ClmContracts import ClmContract
from apps.documents.models.ContractLifecycle.ClmObligations import ClmObligation
from apps.documents.models.VersionControl.Documents import Document


class ClmObligationForm(TenantUniqueMixin, TenantModelForm):
    """Create/edit form for CLM obligations, milestones, and SLA tracking items."""

    # Global `currency` is intentionally excluded from tenant FK checks.
    FK_FIELDS = ("contract", "clause", "owner", "owner_role", "org_unit", "evidence_document", "task")

    class Meta:
        model = ClmObligation
        fields = [
            "contract",
            "clause",
            "title",
            "description",
            "obligation_type",
            "responsible_party",
            "frequency",
            "due_date",
            "next_review_date",
            "notice_lead_days",
            "sla_metric_target",
            "sla_actual_value",
            "financial_exposure",
            "currency",
            "risk_level",
            "owner",
            "owner_role",
            "org_unit",
            "evidence_document",
            "evidence_notes",
            "task",
            "notes",
        ]
        widgets = {
            "contract": forms.Select(attrs={"class": "form-select w-full"}),
            "clause": forms.Select(attrs={"class": "form-select w-full"}),
            "title": forms.TextInput(attrs={"class": "form-input w-full"}),
            "description": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 3}),
            "obligation_type": forms.Select(attrs={"class": "form-select w-full"}),
            "responsible_party": forms.Select(attrs={"class": "form-select w-full"}),
            "frequency": forms.Select(attrs={"class": "form-select w-full"}),
            "due_date": forms.DateInput(attrs={"class": "form-input w-full", "type": "date"}),
            "next_review_date": forms.DateInput(attrs={"class": "form-input w-full", "type": "date"}),
            "notice_lead_days": forms.NumberInput(attrs={"class": "form-input w-full", "min": "0"}),
            "sla_metric_target": forms.TextInput(attrs={"class": "form-input w-full"}),
            "sla_actual_value": forms.TextInput(attrs={"class": "form-input w-full"}),
            "financial_exposure": forms.NumberInput(attrs={"class": "form-input w-full", "step": "0.01", "min": "0"}),
            "currency": forms.Select(attrs={"class": "form-select w-full"}),
            "risk_level": forms.Select(attrs={"class": "form-select w-full"}),
            "owner": forms.Select(attrs={"class": "form-select w-full"}),
            "owner_role": forms.Select(attrs={"class": "form-select w-full"}),
            "org_unit": forms.Select(attrs={"class": "form-select w-full"}),
            "evidence_document": forms.Select(attrs={"class": "form-select w-full"}),
            "evidence_notes": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 2}),
            "task": forms.Select(attrs={"class": "form-select w-full"}),
            "notes": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tenant = self.tenant
        inst = self.instance if self.instance and self.instance.pk else None

        contracts_qs = ClmContract.objects.filter(tenant=tenant).only(
            "id", "number", "title", "tenant_id"
        ).order_by("number")
        _set_capped_choices(self.fields["contract"], contracts_qs, current_id=inst.contract_id if inst else None)

        clauses_qs = ClmClause.objects.filter(tenant=tenant).only(
            "id", "number", "code", "title", "tenant_id"
        ).order_by("category", "code")
        _set_capped_choices(self.fields["clause"], clauses_qs, current_id=inst.clause_id if inst else None)

        self.fields["owner"].queryset = User.objects.filter(tenant=tenant, is_active=True).only(
            "id", "email", "tenant_id"
        ).order_by("username")
        self.fields["owner_role"].queryset = Role.objects.filter(tenant=tenant).only(
            "id", "name", "tenant_id"
        ).order_by("name")
        self.fields["org_unit"].queryset = OrgUnit.objects.filter(tenant=tenant).only(
            "id", "name", "tenant_id"
        ).order_by("name")

        docs_qs = Document.objects.filter(tenant=tenant).only(
            "id", "number", "title", "current_version_label", "tenant_id"
        ).order_by("number")
        _set_capped_choices(self.fields["evidence_document"], docs_qs, current_id=inst.evidence_document_id if inst else None)

        tasks_qs = (
            DocumentTask.objects.filter(tenant=tenant)
            .select_related("document")
            .only("id", "number", "title", "document_id", "document__title", "tenant_id")
            .order_by("-created_at")
        )
        _set_capped_choices(self.fields["task"], tasks_qs, current_id=inst.task_id if inst else None)

        curr_filter = Q(is_active=True)
        if self.instance and self.instance.currency_id:
            curr_filter |= Q(pk=self.instance.currency_id)
        self.fields["currency"].queryset = Currency.objects.filter(curr_filter).only("id", "code").order_by("code")

    def clean(self):
        cleaned = super().clean()
        reject_foreign(self, cleaned, self.FK_FIELDS)
        return cleaned


class ClmObligationTransitionForm(forms.Form):
    """POST transition form for CLM obligation compliance status."""

    target_status = forms.ChoiceField(
        choices=ClmObligation.STATUS_CHOICES,
        widget=forms.Select(attrs={"class": "form-select w-full"}),
    )
    evidence_notes = forms.CharField(
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 2}),
    )
