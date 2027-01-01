import json

from django import forms
from django.db.models import Q

from apps.accounting.models import Currency, PaymentTerm
from apps.accounts.models import User
from apps.core.models import OrgUnit, Party
from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.models.ApprovalWorkflow.DocumentApprovalWorkflows import DocumentApprovalWorkflow
from apps.documents.models.ContractLifecycle.ClmClauses import ClmClause
from apps.documents.models.ContractLifecycle.ClmContracts import ClmContract
from apps.documents.models.DocumentAuthoring.DocumentDrafts import DocumentDraft
from apps.documents.models.DocumentAuthoring.DocumentTemplates import DocumentTemplate
from apps.documents.models.ElectronicForms.ElectronicFormSubmissions import ElectronicFormSubmission
from apps.documents.models.IntegrationEcosystem.DocumentExternalConnectors import DocumentExternalConnector
from apps.documents.models.VersionControl.Documents import Document
from apps.documents.models.VersionControl.DocumentVersions import DocumentVersion
from apps.documents.services.contract_lifecycle import (
    ALLOWED_ENVELOPE_TRANSITIONS,
    validate_no_cycle,
    validate_safe_http_url,
)


class ClmContractForm(TenantUniqueMixin, TenantModelForm):
    """Create/edit form for CLM contracts (workflow stage, envelope status, derived/system fields excluded)."""

    FK_FIELDS = (
        "parent_contract",
        "document",
        "active_version",
        "template",
        "draft",
        "intake_submission",
        "approval_workflow",
        "esign_connector",
        "certificate_document",
        "counterparty",
        "org_unit",
        "legal_counsel",
        "payment_term",
    )

    class Meta:
        model = ClmContract
        fields = [
            "title",
            "contract_type",
            "direction",
            "execution_method",
            "external_envelope_id",
            "external_signing_url",
            "governing_law",
            "jurisdiction",
            "total_contract_value",
            "annual_contract_value",
            "effective_date",
            "expiration_date",
            "term_type",
            "auto_renew",
            "renewal_term_months",
            "renewal_notice_days",
            "assembly_notes",
            "source_module",
            "source_ref_number",
            "parent_contract",
            "document",
            "active_version",
            "template",
            "draft",
            "intake_submission",
            "approval_workflow",
            "esign_connector",
            "certificate_document",
            "counterparty",
            "org_unit",
            "legal_counsel",
            "currency",
            "payment_term",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-input w-full"}),
            "contract_type": forms.Select(attrs={"class": "form-select w-full"}),
            "direction": forms.Select(attrs={"class": "form-select w-full"}),
            "execution_method": forms.Select(attrs={"class": "form-select w-full"}),
            "external_envelope_id": forms.TextInput(attrs={"class": "form-input w-full font-mono"}),
            "external_signing_url": forms.URLInput(
                attrs={"class": "form-input w-full", "placeholder": "https://..."}
            ),
            "governing_law": forms.TextInput(attrs={"class": "form-input w-full"}),
            "jurisdiction": forms.TextInput(attrs={"class": "form-input w-full"}),
            "total_contract_value": forms.NumberInput(attrs={"class": "form-input w-full", "step": "0.01", "min": "0"}),
            "annual_contract_value": forms.NumberInput(attrs={"class": "form-input w-full", "step": "0.01", "min": "0"}),
            "effective_date": forms.DateInput(attrs={"class": "form-input w-full", "type": "date"}),
            "expiration_date": forms.DateInput(attrs={"class": "form-input w-full", "type": "date"}),
            "term_type": forms.Select(attrs={"class": "form-select w-full"}),
            "renewal_term_months": forms.NumberInput(attrs={"class": "form-input w-full", "min": "1"}),
            "renewal_notice_days": forms.NumberInput(attrs={"class": "form-input w-full", "min": "0"}),
            "assembly_notes": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 3}),
            "source_module": forms.Select(attrs={"class": "form-select w-full"}),
            "source_ref_number": forms.TextInput(attrs={"class": "form-input w-full font-mono", "placeholder": "e.g. SC-00010"}),
            "parent_contract": forms.Select(attrs={"class": "form-select w-full"}),
            "document": forms.Select(attrs={"class": "form-select w-full"}),
            "active_version": forms.Select(attrs={"class": "form-select w-full"}),
            "template": forms.Select(attrs={"class": "form-select w-full"}),
            "draft": forms.Select(attrs={"class": "form-select w-full"}),
            "intake_submission": forms.Select(attrs={"class": "form-select w-full"}),
            "approval_workflow": forms.Select(attrs={"class": "form-select w-full"}),
            "esign_connector": forms.Select(attrs={"class": "form-select w-full"}),
            "certificate_document": forms.Select(attrs={"class": "form-select w-full"}),
            "counterparty": forms.Select(attrs={"class": "form-select w-full"}),
            "org_unit": forms.Select(attrs={"class": "form-select w-full"}),
            "legal_counsel": forms.Select(attrs={"class": "form-select w-full"}),
            "currency": forms.Select(attrs={"class": "form-select w-full"}),
            "payment_term": forms.Select(attrs={"class": "form-select w-full"}),
        }
        help_texts = {
            "external_signing_url": "Metadata reference only (http:// or https://). No live eSignature network calls are made.",
            "source_ref_number": "Soft reference to an authoritative sibling contract record (no hard cross-app coupling).",
        }

    def __init__(self, *args, can_edit_esign_connector: bool = True, **kwargs):
        self.can_edit_esign_connector = can_edit_esign_connector
        super().__init__(*args, **kwargs)
        tenant = self.tenant
        parent_qs = ClmContract.objects.filter(tenant=tenant).order_by("number")
        if self.instance and self.instance.pk:
            parent_qs = parent_qs.exclude(pk=self.instance.pk)
        self.fields["parent_contract"].queryset = parent_qs
        docs_qs = Document.objects.filter(tenant=tenant).order_by("number")
        self.fields["document"].queryset = docs_qs
        self.fields["certificate_document"].queryset = docs_qs
        self.fields["active_version"].queryset = DocumentVersion.objects.filter(tenant=tenant).select_related("document").order_by("-created_at")
        self.fields["template"].queryset = DocumentTemplate.objects.filter(tenant=tenant).order_by("name")
        self.fields["draft"].queryset = DocumentDraft.objects.filter(tenant=tenant).order_by("-updated_at")
        self.fields["intake_submission"].queryset = ElectronicFormSubmission.objects.filter(tenant=tenant).order_by("-created_at")
        self.fields["approval_workflow"].queryset = DocumentApprovalWorkflow.objects.filter(tenant=tenant).order_by("-created_at")
        if self.can_edit_esign_connector:
            self.fields["esign_connector"].queryset = DocumentExternalConnector.objects.filter(
                tenant=tenant, connector_family="esignature"
            ).order_by("name")
        else:
            self.fields.pop("esign_connector", None)
        self.fields["counterparty"].queryset = Party.objects.filter(tenant=tenant).order_by("name")
        self.fields["org_unit"].queryset = OrgUnit.objects.filter(tenant=tenant).order_by("name")
        self.fields["legal_counsel"].queryset = User.objects.filter(tenant=tenant, is_active=True).order_by("username")
        self.fields["payment_term"].queryset = PaymentTerm.objects.filter(tenant=tenant).order_by("name")

        # Global Currency (no tenant field): keep active choices plus current instance selection on edit.
        curr_filter = Q(is_active=True)
        if self.instance and self.instance.currency_id:
            curr_filter |= Q(pk=self.instance.currency_id)
        self.fields["currency"].queryset = Currency.objects.filter(curr_filter).order_by("code")

    def clean_external_signing_url(self):
        return validate_safe_http_url(self.cleaned_data.get("external_signing_url") or "")

    def clean(self):
        cleaned = super().clean()
        reject_foreign(self, cleaned, tuple(f for f in self.FK_FIELDS if f in self.fields))

        eff = cleaned.get("effective_date")
        exp = cleaned.get("expiration_date")
        if eff and exp and exp < eff:
            self.add_error("expiration_date", "Expiration date must be on or after effective date.")

        doc = cleaned.get("document")
        ver = cleaned.get("active_version")
        if ver is not None:
            if doc is None:
                self.add_error("active_version", "Select a linked Document before setting an active version.")
            elif ver.document_id != doc.pk:
                self.add_error("active_version", "Active version must belong to the linked Document.")

        connector = cleaned.get("esign_connector")
        if connector is not None and connector.connector_family != "esignature":
            self.add_error("esign_connector", "Selected connector must belong to the eSignature family.")

        source_module = cleaned.get("source_module")
        source_ref = (cleaned.get("source_ref_number") or "").strip()
        if source_module == "none" and source_ref:
            self.add_error("source_ref_number", "Select a source module before specifying a reference number.")

        parent = cleaned.get("parent_contract")
        if parent is not None:
            original_parent = self.instance.parent_contract_id
            self.instance.parent_contract = parent
            try:
                validate_no_cycle(self.instance, "parent_contract", label="contract")
            except forms.ValidationError as exc:
                self.add_error("parent_contract", exc.message_dict.get("parent_contract", exc.messages))
            finally:
                self.instance.parent_contract_id = original_parent

        return cleaned


class ClmContractAssembleForm(forms.Form):
    """Deterministic contract assembly form (no Django Template() or LLM calls)."""

    CLAUSE_TIER_CHOICES = [
        ("preferred", "Preferred Position"),
        ("fallback_tier_1", "Fallback Tier 1"),
        ("fallback_tier_2", "Fallback Tier 2"),
    ]

    OUTPUT_TARGET_CHOICES = [
        ("draft", "Create DocumentDraft (13.1)"),
        ("version", "Create DocumentVersion (13.2)"),
        ("snapshot_only", "Snapshot on Contract Only"),
    ]

    template = forms.ModelChoiceField(
        queryset=DocumentTemplate.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "form-select w-full"}),
    )
    clauses = forms.ModelMultipleChoiceField(
        queryset=ClmClause.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple(),
    )
    clause_tier = forms.ChoiceField(
        choices=CLAUSE_TIER_CHOICES,
        initial="preferred",
        widget=forms.Select(attrs={"class": "form-select w-full"}),
    )
    tokens_json = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "form-textarea w-full font-mono text-xs",
                "rows": 4,
                "placeholder": '{"counterparty_name": "Acme Partner Ltd", "governing_law": "Delaware"}',
            }
        ),
        help_text="Flat JSON object mapping {{token}} placeholders to plain text values.",
    )
    output_target = forms.ChoiceField(
        choices=OUTPUT_TARGET_CHOICES,
        initial="draft",
        widget=forms.Select(attrs={"class": "form-select w-full"}),
    )
    assembly_notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 3}),
    )

    def __init__(self, *args, tenant=None, **kwargs):
        self.tenant = tenant
        super().__init__(*args, **kwargs)
        self.fields["template"].queryset = DocumentTemplate.objects.filter(
            tenant=tenant, is_active=True
        ).order_by("name")
        self.fields["clauses"].queryset = ClmClause.objects.filter(
            tenant=tenant, status="approved"
        ).order_by("category", "code")

    def clean_tokens_json(self):
        raw = (self.cleaned_data.get("tokens_json") or "").strip()
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except ValueError:
            raise forms.ValidationError("Tokens must be valid JSON.")
        if not isinstance(parsed, dict):
            raise forms.ValidationError("Tokens JSON must be an object mapping keys to scalar values.")
        for key, val in parsed.items():
            if not isinstance(key, str):
                raise forms.ValidationError("Token keys must be strings.")
            if isinstance(val, (dict, list)):
                raise forms.ValidationError(f"Token '{key}' must be a scalar value (no nested objects or lists).")
        return parsed

    def clean(self):
        cleaned = super().clean()
        tenant_id = self.tenant.pk if self.tenant is not None else None
        tpl = cleaned.get("template")
        if tpl is not None and tpl.tenant_id != tenant_id:
            self.add_error("template", "Selected template belongs to another workspace.")
        for clause in cleaned.get("clauses") or []:
            if clause.tenant_id != tenant_id:
                self.add_error("clauses", "One or more selected clauses belong to another workspace.")
                break
        if not tpl and not cleaned.get("clauses"):
            raise forms.ValidationError("Select at least one template or approved clause to assemble.")
        return cleaned


class ClmContractStageForm(forms.Form):
    """POST transition form for CLM contract lifecycle stages."""

    target_stage = forms.ChoiceField(
        choices=ClmContract.LIFECYCLE_STAGE_CHOICES,
        widget=forms.Select(attrs={"class": "form-select w-full"}),
    )
    termination_reason = forms.CharField(
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 2}),
    )


class ClmContractEnvelopeForm(TenantUniqueMixin, TenantModelForm):
    """POST metadata form for eSignature connector & envelope lifecycle (no live API calls)."""

    FK_FIELDS = ("esign_connector", "certificate_document")

    class Meta:
        model = ClmContract
        fields = [
            "execution_method",
            "esign_connector",
            "external_envelope_id",
            "external_envelope_status",
            "external_signing_url",
            "certificate_document",
        ]
        widgets = {
            "execution_method": forms.Select(attrs={"class": "form-select w-full"}),
            "esign_connector": forms.Select(attrs={"class": "form-select w-full"}),
            "external_envelope_id": forms.TextInput(attrs={"class": "form-input w-full font-mono"}),
            "external_envelope_status": forms.Select(attrs={"class": "form-select w-full"}),
            "external_signing_url": forms.URLInput(attrs={"class": "form-input w-full", "placeholder": "https://..."}),
            "certificate_document": forms.Select(attrs={"class": "form-select w-full"}),
        }

    def __init__(self, *args, can_edit_esign_connector: bool = True, **kwargs):
        self.can_edit_esign_connector = can_edit_esign_connector
        self._original_envelope_status = (
            kwargs.get("instance").external_envelope_status if kwargs.get("instance") is not None else "not_sent"
        )
        super().__init__(*args, **kwargs)
        tenant = self.tenant
        if self.can_edit_esign_connector:
            self.fields["esign_connector"].queryset = DocumentExternalConnector.objects.filter(
                tenant=tenant, connector_family="esignature"
            ).order_by("name")
        else:
            self.fields.pop("esign_connector", None)
        self.fields["certificate_document"].queryset = Document.objects.filter(tenant=tenant).order_by("number")

    def clean_external_signing_url(self):
        return validate_safe_http_url(self.cleaned_data.get("external_signing_url") or "")

    def clean(self):
        cleaned = super().clean()
        reject_foreign(self, cleaned, tuple(f for f in self.FK_FIELDS if f in self.fields))
        connector = cleaned.get("esign_connector")
        if connector is not None and connector.connector_family != "esignature":
            self.add_error("esign_connector", "Selected connector must belong to the eSignature family.")
        new_status = cleaned.get("external_envelope_status")
        old_status = self._original_envelope_status
        if new_status and new_status != old_status:
            allowed = ALLOWED_ENVELOPE_TRANSITIONS.get(old_status, ())
            if new_status not in allowed:
                self.add_error(
                    "external_envelope_status",
                    f"Cannot change envelope status from '{old_status}' to '{new_status}'.",
                )
        return cleaned
