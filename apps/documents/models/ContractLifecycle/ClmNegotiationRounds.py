from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Max
from django.utils import timezone

from apps.documents.models._base import TenantNumbered
from apps.documents.services.contract_lifecycle import (
    compute_redline_diff,
    compute_turnaround_hours,
)


class ClmNegotiationRound(TenantNumbered):
    """Structured redline/negotiation round ('ball-in-court') tied to a CLM contract."""

    NUMBER_PREFIX = "DRED"

    PARTY_TURN_CHOICES = [
        ("internal", "Internal Legal"),
        ("counterparty", "Counterparty"),
    ]

    PLAYBOOK_POSITION_CHOICES = [
        ("standard", "Standard / Preferred"),
        ("fallback_tier_1", "Fallback Tier 1"),
        ("fallback_tier_2", "Fallback Tier 2"),
        ("custom_deviation", "Custom Deviation"),
        ("walk_away_breach", "Walk-Away Breach"),
    ]

    RISK_LEVEL_CHOICES = [
        ("low", "Low"),
        ("medium", "Medium"),
        ("high", "High"),
        ("critical", "Critical"),
    ]

    STATUS_CHOICES = [
        ("open", "Open"),
        ("internal_review", "Internal Review"),
        ("sent_to_counterparty", "Sent to Counterparty"),
        ("counterparty_response", "Counterparty Response"),
        ("accepted", "Accepted"),
        ("rejected", "Rejected"),
        ("superseded", "Superseded"),
    ]

    STATUS_CSS = {
        "open": "badge-info",
        "internal_review": "badge-amber",
        "sent_to_counterparty": "badge-amber",
        "counterparty_response": "badge-info",
        "accepted": "badge-green",
        "rejected": "badge-red",
        "superseded": "badge-muted",
    }

    POSITION_CSS = {
        "standard": "badge-green",
        "fallback_tier_1": "badge-info",
        "fallback_tier_2": "badge-amber",
        "custom_deviation": "badge-amber",
        "walk_away_breach": "badge-red",
    }

    RISK_CSS = {
        "low": "badge-green",
        "medium": "badge-amber",
        "high": "badge-red",
        "critical": "badge-red",
    }

    CLOSED_STATUSES = ("accepted", "rejected", "superseded")

    contract = models.ForeignKey(
        "documents.ClmContract",
        on_delete=models.CASCADE,
        related_name="negotiation_rounds",
    )
    clause = models.ForeignKey(
        "documents.ClmClause",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="negotiation_rounds",
    )
    round_number = models.PositiveIntegerField(default=0, editable=False)
    party_turn = models.CharField(max_length=16, choices=PARTY_TURN_CHOICES, default="internal", db_index=True)
    title = models.CharField(max_length=200)

    counterparty_party = models.ForeignKey(
        "core.Party",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_negotiation_rounds",
    )
    counterparty_contact_name = models.CharField(max_length=150, blank=True, default="")
    counterparty_contact_email = models.EmailField(max_length=254, blank=True, default="")

    playbook_position_used = models.CharField(
        max_length=24, choices=PLAYBOOK_POSITION_CHOICES, default="standard", db_index=True
    )
    deviation_risk = models.CharField(max_length=12, choices=RISK_LEVEL_CHOICES, default="low", db_index=True)

    baseline_text = models.TextField(blank=True, default="")
    proposed_text = models.TextField(blank=True, default="")
    diff_summary = models.TextField(blank=True, default="", editable=False)
    change_rationale = models.TextField(blank=True, default="")

    status = models.CharField(max_length=28, choices=STATUS_CHOICES, default="open", db_index=True)
    opened_at = models.DateTimeField(default=timezone.now, editable=False)
    responded_at = models.DateTimeField(null=True, blank=True, editable=False)
    turnaround_hours = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, editable=False)
    decision_notes = models.TextField(blank=True, default="")

    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="submitted_clm_rounds",
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="decided_clm_rounds",
    )
    base_version = models.ForeignKey(
        "documents.DocumentVersion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_base_rounds",
    )
    revised_version = models.ForeignKey(
        "documents.DocumentVersion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_revised_rounds",
    )
    share = models.ForeignKey(
        "documents.DocumentShare",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_negotiation_rounds",
    )
    approval_workflow = models.ForeignKey(
        "documents.DocumentApprovalWorkflow",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_negotiation_rounds",
    )
    review_comment = models.ForeignKey(
        "documents.DocumentReviewComment",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clm_negotiation_rounds",
    )

    class Meta:
        ordering = ["contract", "-round_number", "-id"]
        verbose_name = "CLM Negotiation Round"
        verbose_name_plural = "CLM Negotiation Rounds"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="doc_dred_ten_num_uniq"),
            models.UniqueConstraint(fields=["tenant", "contract", "round_number"], name="doc_dred_tnt_ctr_rnd_uniq"),
        ]
        indexes = [
            models.Index(fields=["tenant", "status"], name="doc_dred_tnt_sts_idx"),
            models.Index(fields=["tenant", "party_turn"], name="doc_dred_tnt_trn_idx"),
            models.Index(fields=["tenant", "deviation_risk"], name="doc_dred_tnt_rsk_idx"),
            models.Index(fields=["tenant", "-opened_at"], name="doc_dred_tnt_opn_idx"),
        ]

    def __str__(self):
        return f"{self.number} — Round {self.round_number}: {self.title}"

    @property
    def status_badge(self) -> str:
        return self.STATUS_CSS.get(self.status, "badge-slate")

    @property
    def position_badge(self) -> str:
        return self.POSITION_CSS.get(self.playbook_position_used, "badge-slate")

    @property
    def risk_badge(self) -> str:
        return self.RISK_CSS.get(self.deviation_risk, "badge-slate")

    @property
    def is_closed(self) -> bool:
        return self.status in self.CLOSED_STATUSES

    def _effective_texts(self) -> tuple[str, str]:
        baseline_src = self.baseline_text or (
            self.base_version.extracted_text if self.base_version_id and self.base_version else ""
        )
        proposed_src = self.proposed_text or (
            self.revised_version.extracted_text if self.revised_version_id and self.revised_version else ""
        )
        return baseline_src or "", proposed_src or ""

    def clean(self):
        super().clean()
        errors = {}

        if self.responded_at and self.opened_at and self.responded_at < self.opened_at:
            errors["responded_at"] = "Response timestamp cannot precede opened timestamp."

        if self.tenant_id:
            tenant_fks = (
                "contract",
                "clause",
                "counterparty_party",
                "submitted_by",
                "decided_by",
                "base_version",
                "revised_version",
                "share",
                "approval_workflow",
                "review_comment",
            )
            for fk_name in tenant_fks:
                fk_obj = getattr(self, fk_name, None) if getattr(self, f"{fk_name}_id", None) else None
                if fk_obj is not None and getattr(fk_obj, "tenant_id", None) != self.tenant_id:
                    errors[fk_name] = "Selected record belongs to another workspace."

        doc_linked_fks = ("base_version", "revised_version", "share", "approval_workflow", "review_comment")
        if self.contract_id:
            doc_id = self.contract.document_id
            for fk_name in doc_linked_fks:
                fk_obj = getattr(self, fk_name, None) if getattr(self, f"{fk_name}_id", None) else None
                if fk_obj is not None:
                    if not doc_id:
                        errors[fk_name] = (
                            f"Link a DMS document to the contract before attaching a {fk_name.replace('_', ' ')}."
                        )
                    elif getattr(fk_obj, "document_id", None) != doc_id:
                        errors[fk_name] = (
                            f"Linked {fk_name.replace('_', ' ')} must belong to the contract's DMS document."
                        )
        if (
            self.base_version_id
            and self.revised_version_id
            and self.base_version.document_id != self.revised_version.document_id
        ):
            errors["revised_version"] = "Base version and revised version must belong to the same document."

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        diff_inputs = {"baseline_text", "proposed_text", "base_version", "revised_version", "diff_summary"}
        recompute_diff = update_fields is None or bool(diff_inputs.intersection(update_fields))
        if not self.round_number and self.tenant_id and self.contract_id:
            from apps.documents.models.ContractLifecycle.ClmContracts import ClmContract

            with transaction.atomic():
                ClmContract.objects.select_for_update().filter(
                    tenant_id=self.tenant_id, pk=self.contract_id
                ).values_list("pk", flat=True).first()
                max_round = (
                    ClmNegotiationRound.objects.filter(
                        tenant_id=self.tenant_id, contract_id=self.contract_id
                    ).aggregate(m=Max("round_number"))["m"]
                    or 0
                )
                self.round_number = max_round + 1
                if recompute_diff:
                    baseline_src, proposed_src = self._effective_texts()
                    self.diff_summary = compute_redline_diff(baseline_src, proposed_src)["diff_text"]
                self.turnaround_hours = compute_turnaround_hours(self.opened_at, self.responded_at)
                return super().save(*args, **kwargs)
        if recompute_diff:
            baseline_src, proposed_src = self._effective_texts()
            self.diff_summary = compute_redline_diff(baseline_src, proposed_src)["diff_text"]
        self.turnaround_hours = compute_turnaround_hours(self.opened_at, self.responded_at)
        return super().save(*args, **kwargs)
