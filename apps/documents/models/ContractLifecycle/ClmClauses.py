from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.documents.models._base import TenantNumbered
from apps.documents.services.contract_lifecycle import (
    CLAUSE_CODE_RE,
    VALID_CONTRACT_TYPES,
    validate_deviation_triggers,
    validate_no_cycle,
)


class ClmClause(TenantNumbered):
    """Reusable legal clause library entry with multi-tier fallbacks and playbook rules."""

    NUMBER_PREFIX = "DCLS"

    CATEGORY_CHOICES = [
        ("indemnification", "Indemnification"),
        ("limitation_of_liability", "Limitation of Liability"),
        ("confidentiality", "Confidentiality"),
        ("ip_ownership", "IP Ownership"),
        ("payment_terms", "Payment Terms"),
        ("termination", "Termination"),
        ("renewal", "Renewal"),
        ("governing_law", "Governing Law"),
        ("data_privacy", "Data Privacy"),
        ("sla_warranty", "SLA & Warranty"),
        ("force_majeure", "Force Majeure"),
        ("dispute_resolution", "Dispute Resolution"),
        ("compliance_audit", "Compliance & Audit"),
        ("insurance", "Insurance"),
        ("assignment", "Assignment"),
        ("other", "Other"),
    ]

    RISK_LEVEL_CHOICES = [
        ("low", "Low"),
        ("medium", "Medium"),
        ("high", "High"),
        ("critical", "Critical"),
    ]

    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("pending_approval", "Pending Approval"),
        ("approved", "Approved"),
        ("deprecated", "Deprecated"),
    ]

    STATUS_CSS = {
        "draft": "badge-slate",
        "pending_approval": "badge-amber",
        "approved": "badge-green",
        "deprecated": "badge-muted",
    }

    RISK_CSS = {
        "low": "badge-green",
        "medium": "badge-amber",
        "high": "badge-red",
        "critical": "badge-red",
    }

    code = models.CharField(max_length=50)
    title = models.CharField(max_length=200)
    category = models.CharField(max_length=28, choices=CATEGORY_CHOICES, default="other", db_index=True)
    jurisdiction = models.CharField(max_length=80, blank=True, default="")
    governing_law = models.CharField(max_length=100, blank=True, default="")
    applicable_contract_types = models.JSONField(blank=True, default=list)

    preferred_text = models.TextField()
    fallback_tier_1_text = models.TextField(blank=True, default="")
    fallback_tier_2_text = models.TextField(blank=True, default="")
    walk_away_position = models.TextField(blank=True, default="")
    guidance_notes = models.TextField(blank=True, default="")

    risk_level = models.CharField(max_length=12, choices=RISK_LEVEL_CHOICES, default="low", db_index=True)
    deviation_triggers = models.JSONField(blank=True, default=dict)
    version = models.CharField(max_length=20, default="1.0")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="draft", db_index=True)

    is_pre_approved = models.BooleanField(default=False)
    is_mandatory = models.BooleanField(default=False)
    is_locked = models.BooleanField(default=False)
    effective_from = models.DateField(null=True, blank=True)
    superseded_at = models.DateTimeField(null=True, blank=True, editable=False)
    usage_count = models.PositiveIntegerField(default=0, editable=False)

    parent_clause = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="localized_variants",
    )
    template_section = models.ForeignKey(
        "documents.TemplateSection",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_clauses",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_clm_clauses",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_clm_clauses",
    )
    escalation_role = models.ForeignKey(
        "accounts.Role",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_escalation_clauses",
    )

    class Meta:
        ordering = ["category", "code", "-updated_at"]
        verbose_name = "CLM Clause"
        verbose_name_plural = "CLM Clauses"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_dcls_ten_num_uniq"),
            models.UniqueConstraint(fields=["tenant", "code"], name="doc_dcls_ten_code_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "status"], name="doc_dcls_tnt_sts_idx"),
            models.Index(fields=["tenant", "category"], name="doc_dcls_tnt_cat_idx"),
            models.Index(fields=["tenant", "risk_level"], name="doc_dcls_tnt_rsk_idx"),
            models.Index(fields=["tenant", "jurisdiction"], name="doc_dcls_tnt_jur_idx"),
            models.Index(fields=["tenant", "owner"], name="doc_dcls_tnt_own_idx"),
            models.Index(fields=["tenant", "category", "code"], name="doc_dcls_tnt_cat_cod_idx"),
        ]

    def __str__(self):
        return f"{self.number} — {self.code} ({self.title})"

    @property
    def status_badge(self) -> str:
        return self.STATUS_CSS.get(self.status, "badge-slate")

    @property
    def risk_badge(self) -> str:
        return self.RISK_CSS.get(self.risk_level, "badge-slate")

    @property
    def has_fallbacks(self) -> bool:
        return bool((self.fallback_tier_1_text or "").strip() or (self.fallback_tier_2_text or "").strip())

    def get_position_text(self, tier: str = "preferred") -> str:
        mapping = {
            "preferred": self.preferred_text or "",
            "fallback_tier_1": self.fallback_tier_1_text or "",
            "fallback_tier_2": self.fallback_tier_2_text or "",
            "walk_away": self.walk_away_position or "",
        }
        return mapping.get(tier, "")

    def clean(self):
        super().clean()
        errors = {}
        normalized_code = (self.code or "").strip().upper()
        if not CLAUSE_CODE_RE.match(normalized_code):
            errors["code"] = "Code must start with A-Z or 0-9 and use only A-Z, 0-9, '_', '.', or '-' (max 50 chars)."
        self.code = normalized_code

        if self.applicable_contract_types is not None:
            if not isinstance(self.applicable_contract_types, list):
                errors["applicable_contract_types"] = "Applicable contract types must be a JSON list."
            else:
                invalid = [ct for ct in self.applicable_contract_types if not isinstance(ct, str) or ct not in VALID_CONTRACT_TYPES]
                if invalid:
                    errors["applicable_contract_types"] = f"Invalid contract types: {', '.join(map(str, invalid))}."

        ok, trig_errors = validate_deviation_triggers(self.deviation_triggers)
        if not ok:
            errors["deviation_triggers"] = " ".join(trig_errors)

        if self.tenant_id:
            for fk_name in ("parent_clause", "template_section", "owner", "approved_by", "escalation_role"):
                fk_obj = getattr(self, fk_name, None) if getattr(self, f"{fk_name}_id", None) else None
                if fk_obj is not None and getattr(fk_obj, "tenant_id", None) != self.tenant_id:
                    errors[fk_name] = "Selected record belongs to another workspace."

        if errors:
            raise ValidationError(errors)

        validate_no_cycle(self, "parent_clause", label="clause")

    def save(self, *args, **kwargs):
        self.code = (self.code or "").strip().upper()
        return super().save(*args, **kwargs)
