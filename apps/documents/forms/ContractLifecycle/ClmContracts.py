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


def _set_capped_choices(field, qs, *, current_id=None, rows=None, limit=200):
    """Set bounded dropdown choices without slicing field.queryset (preserves POST .get())."""
    field.queryset = qs
    if rows is None:
        rows = list(qs[:limit])
        if current_id and all(r.pk != current_id for r in rows):
            current = qs.filter(pk=current_id).first()
            if current is not None:
                rows.insert(0, current)
    prefix = [("", field.empty_label)] if field.empty_label is not None else []
    field.choices = prefix + [(r.pk, str(r)) for r in rows]


def _load_capped_rows(qs, *, current_ids=(), limit=200):
    rows = list(qs[:limit])
    seen = {r.pk for r in rows}
    missing = [cid for cid in current_ids if cid and cid not in seen]
    if missing:
        for obj in qs.filter(pk__in=missing):
            rows.insert(0, obj)
    return rows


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
            "auto_renew": forms.CheckboxInput(attrs={"class": "form-check"}),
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
        inst = self.instance if self.instance and self.instance.pk else None

        parent_qs = ClmContract.objects.filter(tenant=tenant).only("id", "number", "title", "tenant_id").order_by("number")
        if inst is not None:
            parent_qs = parent_qs.exclude(pk=inst.pk)
        _set_capped_choices(self.fields["parent_contract"], parent_qs, current_id=inst.parent_contract_id if inst else None)

        docs_qs = Document.objects.filter(tenant=tenant).only(
            "id", "number", "title", "current_version_label", "tenant_id"
        ).order_by("number")
        doc_rows = _load_capped_rows(
            docs_qs,
            current_ids=(inst.document_id if inst else None, inst.certificate_document_id if inst else None),
        )
        _set_capped_choices(self.fields["document"], docs_qs, rows=doc_rows)
        _set_capped_choices(self.fields["certificate_document"], docs_qs, rows=doc_rows)

        versions_qs = (
            DocumentVersion.objects.filter(tenant=tenant)
            .select_related("document")
            .only("id", "number", "version_label", "document_id", "document__number", "tenant_id")
            .order_by("-created_at")
        )
        _set_capped_choices(self.fields["active_version"], versions_qs, current_id=inst.active_version_id if inst else None)

        tpl_qs = DocumentTemplate.objects.filter(tenant=tenant).only(
            "id", "number", "name", "version", "tenant_id"
        ).order_by("name")
        _set_capped_choices(self.fields["template"], tpl_qs, current_id=inst.template_id if inst else None)

        draft_qs = DocumentDraft.objects.filter(tenant=tenant).only(
            "id", "number", "title", "draft_version", "tenant_id"
        ).order_by("-updated_at")
        _set_capped_choices(self.fields["draft"], draft_qs, current_id=inst.draft_id if inst else None)

        intake_qs = (
            ElectronicFormSubmission.objects.filter(tenant=tenant)
            .select_related("form")
            .only("id", "number", "status", "form_id", "form__number", "tenant_id")
            .order_by("-created_at")
        )
        _set_capped_choices(self.fields["intake_submission"], intake_qs, current_id=inst.intake_submission_id if inst else None)

        wf_qs = DocumentApprovalWorkflow.objects.filter(tenant=tenant).only(
            "id", "number", "title", "status", "document_id", "tenant_id"
        ).order_by("-created_at")
        _set_capped_choices(self.fields["approval_workflow"], wf_qs, current_id=inst.approval_workflow_id if inst else None)

        if self.can_edit_esign_connector:
            conn_qs = DocumentExternalConnector.objects.filter(
                tenant=tenant, connector_family="esignature"
            ).only("id", "number", "name", "connector_family", "tenant_id").order_by("name")
            _set_capped_choices(self.fields["esign_connector"], conn_qs, current_id=inst.esign_connector_id if inst else None)
        else:
            self.fields.pop("esign_connector", None)

        self.fields["counterparty"].queryset = Party.objects.filter(tenant=tenant).only("id", "name", "tenant_id").order_by("name")
        self.fields["org_unit"].queryset = OrgUnit.objects.filter(tenant=tenant).only("id", "name", "tenant_id").order_by("name")
        self.fields["legal_counsel"].queryset = User.objects.filter(tenant=tenant, is_active=True).only("id", "email", "tenant_id").order_by("username")
        self.fields["payment_term"].queryset = PaymentTerm.objects.filter(tenant=tenant).only("id", "name", "tenant_id").order_by("name")

        # Global Currency (no tenant field): keep active choices plus current instance selection on edit.
        curr_filter = Q(is_active=True)
        if self.instance and self.instance.currency_id:
            curr_filter |= Q(pk=self.instance.currency_id)
        self.fields["currency"].queryset = Currency.objects.filter(curr_filter).only("id", "code").order_by("code")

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

        wf = cleaned.get("approval_workflow")
        if wf is not None:
            if doc is None:
                self.add_error("approval_workflow", "Select a linked Document before setting an approval workflow.")
            elif wf.document_id != doc.pk:
                self.add_error("approval_workflow", "Approval workflow must belong to the linked Document.")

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
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check"}),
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
        ).only("id", "number", "name", "version", "tenant_id").order_by("name")
        self.fields["clauses"].queryset = ClmClause.objects.filter(
            tenant=tenant, status="approved"
        ).only("id", "number", "code", "title", "tenant_id").order_by("category", "code")

    def clean_tokens_json(self):
        raw = (self.cleaned_data.get("tokens_json") or "").strip()
        if not raw:
            return {}
        if len(raw) > 32_768:
            raise forms.ValidationError("Tokens JSON cannot exceed 32,768 characters.")
        try:
            parsed = json.loads(raw)
        except ValueError:
            raise forms.ValidationError("Tokens must be valid JSON.")
        if not isinstance(parsed, dict):
            raise forms.ValidationError("Tokens JSON must be an object mapping keys to scalar values.")
        if len(parsed) > 100:
            raise forms.ValidationError("Tokens JSON cannot contain more than 100 keys.")
        for key, val in parsed.items():
            if not isinstance(key, str) or len(key) > 64:
                raise forms.ValidationError("Token keys must be strings up to 64 characters.")
            if isinstance(val, bool) or not isinstance(val, (str, int, float, type(None))):
                raise forms.ValidationError(
                    f"Token '{key}' must be a string, number, or null (no booleans, objects, or lists)."
                )
            if isinstance(val, str) and len(val) > 2_000:
                raise forms.ValidationError(f"Token '{key}' value cannot exceed 2,000 characters.")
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
        super().__init__(*args, **kwargs)
        self._original_envelope_status = (
            self.instance.external_envelope_status
            if self.instance is not None and self.instance.pk
            else "not_sent"
        )
        tenant = self.tenant
        inst = self.instance if self.instance and self.instance.pk else None
        if self.can_edit_esign_connector:
            conn_qs = DocumentExternalConnector.objects.filter(
                tenant=tenant, connector_family="esignature"
            ).only("id", "number", "name", "connector_family", "tenant_id").order_by("name")
            _set_capped_choices(self.fields["esign_connector"], conn_qs, current_id=inst.esign_connector_id if inst else None)
        else:
            self.fields.pop("esign_connector", None)
        docs_qs = Document.objects.filter(tenant=tenant).only(
            "id", "number", "title", "current_version_label", "tenant_id"
        ).order_by("number")
        _set_capped_choices(self.fields["certificate_document"], docs_qs, current_id=inst.certificate_document_id if inst else None)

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
