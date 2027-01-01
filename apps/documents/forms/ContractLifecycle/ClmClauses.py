from django import forms

from apps.accounts.models import Role
from apps.documents.forms._common import TenantModelForm, TenantUniqueMixin, reject_foreign
from apps.documents.forms.ContractLifecycle.ClmContracts import _set_capped_choices
from apps.documents.models.ContractLifecycle.ClmClauses import ClmClause
from apps.documents.models.DocumentAuthoring.TemplateSections import TemplateSection
from apps.documents.services.contract_lifecycle import (
    CLAUSE_CODE_RE,
    VALID_CONTRACT_TYPES,
    validate_deviation_triggers,
    validate_no_cycle,
)


class ClmClauseForm(TenantUniqueMixin, TenantModelForm):
    """Create/edit form for reusable CLM clauses (workflow/system fields excluded)."""

    FK_FIELDS = ("parent_clause", "template_section", "escalation_role")

    class Meta:
        model = ClmClause
        fields = [
            "code",
            "title",
            "category",
            "jurisdiction",
            "governing_law",
            "applicable_contract_types",
            "preferred_text",
            "fallback_tier_1_text",
            "fallback_tier_2_text",
            "walk_away_position",
            "guidance_notes",
            "risk_level",
            "deviation_triggers",
            "version",
            "is_pre_approved",
            "is_mandatory",
            "effective_from",
            "parent_clause",
            "template_section",
            "escalation_role",
        ]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-input w-full font-mono uppercase", "placeholder": "e.g. IND-MASTER"}),
            "title": forms.TextInput(attrs={"class": "form-input w-full"}),
            "category": forms.Select(attrs={"class": "form-select w-full"}),
            "jurisdiction": forms.TextInput(attrs={"class": "form-input w-full", "placeholder": "e.g. US-DE, EU-GDPR, UK"}),
            "governing_law": forms.TextInput(attrs={"class": "form-input w-full"}),
            "applicable_contract_types": forms.Textarea(
                attrs={"class": "form-textarea w-full font-mono text-xs", "rows": 2, "placeholder": '["msa", "sow"]'}
            ),
            "preferred_text": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 5}),
            "fallback_tier_1_text": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 4}),
            "fallback_tier_2_text": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 4}),
            "walk_away_position": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 3}),
            "guidance_notes": forms.Textarea(attrs={"class": "form-textarea w-full", "rows": 3}),
            "risk_level": forms.Select(attrs={"class": "form-select w-full"}),
            "deviation_triggers": forms.Textarea(
                attrs={
                    "class": "form-textarea w-full font-mono text-xs",
                    "rows": 4,
                    "placeholder": '{"forbidden_terms": ["unlimited liability"], "requires_escalation_on_deviation": true}',
                }
            ),
            "version": forms.TextInput(attrs={"class": "form-input w-full font-mono"}),
            "is_pre_approved": forms.CheckboxInput(attrs={"class": "form-check"}),
            "is_mandatory": forms.CheckboxInput(attrs={"class": "form-check"}),
            "effective_from": forms.DateInput(attrs={"class": "form-input w-full", "type": "date"}),
            "parent_clause": forms.Select(attrs={"class": "form-select w-full"}),
            "template_section": forms.Select(attrs={"class": "form-select w-full"}),
            "escalation_role": forms.Select(attrs={"class": "form-select w-full"}),
        }
        help_texts = {
            "deviation_triggers": (
                "JSON object allowing only: forbidden_terms, required_jurisdictions, "
                "numeric_thresholds, and requires_escalation_on_deviation (no regex or expressions)."
            ),
            "applicable_contract_types": 'JSON list of contract type keys, e.g. ["msa", "sow", "nda"].',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tenant = self.tenant
        inst = self.instance if self.instance and self.instance.pk else None

        parent_qs = ClmClause.objects.filter(tenant=tenant).only(
            "id", "number", "code", "title", "tenant_id"
        ).order_by("code")
        if inst is not None:
            parent_qs = parent_qs.exclude(pk=inst.pk)
        _set_capped_choices(self.fields["parent_clause"], parent_qs, current_id=inst.parent_clause_id if inst else None)

        sections_qs = (
            TemplateSection.objects.filter(tenant=tenant)
            .select_related("template")
            .only("id", "number", "title", "template_id", "template__name", "tenant_id")
            .order_by("title")
        )
        _set_capped_choices(self.fields["template_section"], sections_qs, current_id=inst.template_section_id if inst else None)

        self.fields["escalation_role"].queryset = Role.objects.filter(tenant=tenant).only(
            "id", "name", "tenant_id"
        ).order_by("name")

    def clean_code(self):
        code = (self.cleaned_data.get("code") or "").strip().upper()
        if not CLAUSE_CODE_RE.match(code):
            raise forms.ValidationError(
                "Code must start with A-Z or 0-9 and contain only A-Z, 0-9, '_', '.', or '-' (max 50 chars)."
            )
        qs = ClmClause.objects.filter(tenant=self.tenant, code=code)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("A clause with this code already exists in this workspace.")
        return code

    def clean_applicable_contract_types(self):
        data = self.cleaned_data.get("applicable_contract_types")
        if data is None:
            return []
        if not isinstance(data, list):
            raise forms.ValidationError("Applicable contract types must be a JSON list.")
        invalid = [item for item in data if not isinstance(item, str) or item not in VALID_CONTRACT_TYPES]
        if invalid:
            raise forms.ValidationError(f"Invalid contract types: {', '.join(map(str, invalid))}.")
        return data

    def clean_deviation_triggers(self):
        data = self.cleaned_data.get("deviation_triggers")
        if data is None:
            return {}
        ok, errors = validate_deviation_triggers(data)
        if not ok:
            raise forms.ValidationError(" ".join(errors))
        return data

    def clean(self):
        cleaned = super().clean()
        reject_foreign(self, cleaned, self.FK_FIELDS)
        parent = cleaned.get("parent_clause")
        if parent is not None:
            original_parent = self.instance.parent_clause_id
            self.instance.parent_clause = parent
            try:
                validate_no_cycle(self.instance, "parent_clause", label="clause")
            except forms.ValidationError as exc:
                self.add_error("parent_clause", exc.message_dict.get("parent_clause", exc.messages))
            finally:
                self.instance.parent_clause_id = original_parent
        return cleaned
