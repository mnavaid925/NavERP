from django import forms

from apps.core.models import Party
from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.models.ApprovalWorkflow.DocumentApprovalWorkflows import DocumentApprovalWorkflow
from apps.documents.models.ApprovalWorkflow.DocumentReviewComments import DocumentReviewComment
from apps.documents.models.CollaborationSharing.DocumentShares import DocumentShare
from apps.documents.models.ContractLifecycle.ClmClauses import ClmClause
from apps.documents.models.ContractLifecycle.ClmContracts import ClmContract
from apps.documents.models.ContractLifecycle.ClmNegotiationRounds import ClmNegotiationRound
from apps.documents.models.VersionControl.DocumentVersions import DocumentVersion


class ClmNegotiationRoundForm(TenantUniqueMixin, TenantModelForm):
    """Create/edit form for CLM negotiation & redline rounds."""

    FK_FIELDS = (
        "contract",
        "clause",
        "counterparty_party",
        "base_version",
        "revised_version",
        "share",
        "approval_workflow",
        "review_comment",
    )

    class Meta:
        model = ClmNegotiationRound
        fields = [
            "contract",
            "clause",
            "party_turn",
            "title",
            "counterparty_party",
            "counterparty_contact_name",
            "counterparty_contact_email",
            "playbook_position_used",
            "deviation_risk",
            "baseline_text",
            "proposed_text",
            "change_rationale",
            "base_version",
            "revised_version",
            "share",
            "approval_workflow",
            "review_comment",
        ]
        widgets = {
            "contract": forms.Select(attrs={"class": "form-select w-full"}),
            "clause": forms.Select(attrs={"class": "form-select w-full"}),
            "party_turn": forms.Select(attrs={"class": "form-select w-full"}),
            "title": forms.TextInput(attrs={"class": "form-input w-full"}),
            "counterparty_party": forms.Select(attrs={"class": "form-select w-full"}),
            "counterparty_contact_name": forms.TextInput(attrs={"class": "form-input w-full"}),
            "counterparty_contact_email": forms.EmailInput(attrs={"class": "form-input w-full"}),
            "playbook_position_used": forms.Select(attrs={"class": "form-select w-full"}),
            "deviation_risk": forms.Select(attrs={"class": "form-select w-full"}),
            "baseline_text": forms.Textarea(attrs={"class": "form-textarea w-full font-mono text-xs", "rows": 5}),
            "proposed_text": forms.Textarea(attrs={"class": "form-textarea w-full font-mono text-xs", "rows": 5}),
            "change_rationale": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 3}),
            "base_version": forms.Select(attrs={"class": "form-select w-full"}),
            "revised_version": forms.Select(attrs={"class": "form-select w-full"}),
            "share": forms.Select(attrs={"class": "form-select w-full"}),
            "approval_workflow": forms.Select(attrs={"class": "form-select w-full"}),
            "review_comment": forms.Select(attrs={"class": "form-select w-full"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tenant = self.tenant
        self.fields["contract"].queryset = ClmContract.objects.filter(tenant=tenant).order_by("number")
        self.fields["clause"].queryset = ClmClause.objects.filter(tenant=tenant).order_by("category", "code")
        self.fields["counterparty_party"].queryset = Party.objects.filter(tenant=tenant).order_by("name")
        versions_qs = DocumentVersion.objects.filter(tenant=tenant).select_related("document").order_by("-created_at")
        self.fields["base_version"].queryset = versions_qs
        self.fields["revised_version"].queryset = versions_qs
        self.fields["share"].queryset = DocumentShare.objects.filter(tenant=tenant).order_by("-created_at")
        self.fields["approval_workflow"].queryset = DocumentApprovalWorkflow.objects.filter(tenant=tenant).order_by("-created_at")
        self.fields["review_comment"].queryset = DocumentReviewComment.objects.filter(tenant=tenant).order_by("-created_at")

    def clean(self):
        cleaned = super().clean()
        reject_foreign(self, cleaned, self.FK_FIELDS)
        contract = cleaned.get("contract")
        if contract is not None and contract.document_id:
            doc_id = contract.document_id
            for fk_name in ("base_version", "revised_version", "share", "approval_workflow", "review_comment"):
                fk_obj = cleaned.get(fk_name)
                if fk_obj is not None and getattr(fk_obj, "document_id", None) != doc_id:
                    self.add_error(
                        fk_name,
                        f"Linked {fk_name.replace('_', ' ')} must belong to the contract's DMS document.",
                    )
        return cleaned


class ClmNegotiationDecisionForm(forms.Form):
    """POST transition form for negotiation round status decisions."""

    target_status = forms.ChoiceField(
        choices=ClmNegotiationRound.STATUS_CHOICES,
        widget=forms.Select(attrs={"class": "form-select w-full"}),
    )
    decision_notes = forms.CharField(
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 2}),
    )
