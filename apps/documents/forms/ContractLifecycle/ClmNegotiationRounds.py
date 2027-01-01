from django import forms

from apps.core.models import Party
from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.forms.ContractLifecycle.ClmContracts import _load_capped_rows, _set_capped_choices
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
        inst = self.instance if self.instance and self.instance.pk else None

        contracts_qs = ClmContract.objects.filter(tenant=tenant).only(
            "id", "number", "title", "document_id", "tenant_id"
        ).order_by("number")
        _set_capped_choices(self.fields["contract"], contracts_qs, current_id=inst.contract_id if inst else None)

        clauses_qs = ClmClause.objects.filter(tenant=tenant).only(
            "id", "number", "code", "title", "tenant_id"
        ).order_by("category", "code")
        _set_capped_choices(self.fields["clause"], clauses_qs, current_id=inst.clause_id if inst else None)

        self.fields["counterparty_party"].queryset = Party.objects.filter(tenant=tenant).only(
            "id", "name", "tenant_id"
        ).order_by("name")

        versions_qs = (
            DocumentVersion.objects.filter(tenant=tenant)
            .select_related("document")
            .only("id", "number", "version_label", "document_id", "document__number", "tenant_id")
            .order_by("-created_at")
        )
        ver_rows = _load_capped_rows(
            versions_qs,
            current_ids=(inst.base_version_id if inst else None, inst.revised_version_id if inst else None),
        )
        _set_capped_choices(self.fields["base_version"], versions_qs, rows=ver_rows)
        _set_capped_choices(self.fields["revised_version"], versions_qs, rows=ver_rows)

        shares_qs = (
            DocumentShare.objects.filter(tenant=tenant)
            .select_related("document")
            .only("id", "number", "share_type", "document_id", "document__title", "tenant_id")
            .order_by("-created_at")
        )
        _set_capped_choices(self.fields["share"], shares_qs, current_id=inst.share_id if inst else None)

        wf_qs = DocumentApprovalWorkflow.objects.filter(tenant=tenant).only(
            "id", "number", "title", "status", "document_id", "tenant_id"
        ).order_by("-created_at")
        _set_capped_choices(self.fields["approval_workflow"], wf_qs, current_id=inst.approval_workflow_id if inst else None)

        comments_qs = (
            DocumentReviewComment.objects.filter(tenant=tenant)
            .select_related("author")
            .only("id", "number", "page_number", "annotation_type", "document_id", "author_id", "author__username", "tenant_id")
            .order_by("-created_at")
        )
        _set_capped_choices(self.fields["review_comment"], comments_qs, current_id=inst.review_comment_id if inst else None)

    def clean(self):
        cleaned = super().clean()
        reject_foreign(self, cleaned, self.FK_FIELDS)
        contract = cleaned.get("contract")
        doc_linked_fks = ("base_version", "revised_version", "share", "approval_workflow", "review_comment")
        if contract is not None:
            doc_id = contract.document_id
            for fk_name in doc_linked_fks:
                fk_obj = cleaned.get(fk_name)
                if fk_obj is not None:
                    if not doc_id:
                        self.add_error(
                            fk_name,
                            f"Link a DMS document to the contract before attaching a {fk_name.replace('_', ' ')}.",
                        )
                    elif getattr(fk_obj, "document_id", None) != doc_id:
                        self.add_error(
                            fk_name,
                            f"Linked {fk_name.replace('_', ' ')} must belong to the contract's DMS document.",
                        )
        base_ver = cleaned.get("base_version")
        rev_ver = cleaned.get("revised_version")
        if base_ver is not None and rev_ver is not None and base_ver.document_id != rev_ver.document_id:
            self.add_error("revised_version", "Base version and revised version must belong to the same document.")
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
