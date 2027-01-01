"""Pure-logic domain helpers for Sub-module 13.16 Contract Lifecycle Management (CLM).

All assembly, redline diffing, deviation rule evaluation, risk scoring, cycle checking,
URL sanitization, and lifecycle transitions are deterministic and run locally without
external HTTP/LLM calls, Django Template() rendering (zero SSTI), eval()/exec(), or
unbounded regex matching (zero ReDoS).
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.html import escape

MAX_DIFF_CHARS = 50_000
MAX_DIFF_INPUT_LINES = 1_000
MAX_DIFF_LINES = 2_000
MAX_SIMILARITY_CHARS = 5_000
MAX_ASSEMBLED_CHARS = 250_000
MAX_CYCLE_DEPTH = 50
MAX_TRIGGER_ITEMS = 50
MAX_TRIGGER_STRING_LEN = 200
MAX_CSV_ROWS = 10_000
MAX_NOTICE_DAYS = 36_500
MAX_DECIMAL_STR_LEN = 40
MAX_DECIMAL_MAGNITUDE = Decimal("1e18")

CLAUSE_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_.-]{0,49}\Z")
TOKEN_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")
ALLOWED_HTTP_SCHEMES = frozenset({"http", "https"})
SUPPORTED_THRESHOLD_OPS = frozenset({"gt", "gte", "lt", "lte"})
ALLOWED_TRIGGER_KEYS = frozenset(
    {
        "forbidden_terms",
        "required_jurisdictions",
        "numeric_thresholds",
        "requires_escalation_on_deviation",
    }
)
ALLOWED_CLAUSE_TIERS = frozenset(
    {"preferred", "fallback_tier_1", "fallback_tier_2", "walk_away"}
)
VALID_CONTRACT_TYPES = frozenset(
    {
        "msa",
        "sow",
        "nda",
        "dpa",
        "sla",
        "saas_subscription",
        "procurement_supply",
        "service_agreement",
        "lease",
        "employment",
        "partnership",
        "amendment",
        "renewal",
        "other",
    }
)

ALLOWED_CLAUSE_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "draft": ("pending_approval", "approved", "deprecated"),
    "pending_approval": ("approved", "draft", "deprecated"),
    "approved": ("deprecated",),
    "deprecated": ("draft",),
}

ALLOWED_STAGE_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "draft": ("internal_review", "negotiation", "terminated", "archived"),
    "internal_review": ("draft", "negotiation", "pending_approval", "terminated"),
    "negotiation": ("internal_review", "pending_approval", "terminated"),
    "pending_approval": ("negotiation", "pending_signature", "terminated"),
    "pending_signature": ("pending_approval", "executed", "terminated"),
    "executed": ("active", "terminated", "archived"),
    "active": ("expiring_soon", "renewed", "terminated", "expired", "archived"),
    "expiring_soon": ("active", "renewed", "terminated", "expired", "archived"),
    "renewed": ("active", "archived"),
    "terminated": ("archived",),
    "expired": ("renewed", "archived"),
    "archived": (),
}

ADMIN_ONLY_STAGES = frozenset({"terminated", "archived"})
IMMUTABLE_CONTRACT_STAGES = frozenset({"executed", "active", "expiring_soon", "renewed", "archived"})
TERMINAL_CONTRACT_STAGES = frozenset({"terminated", "archived"})
PRE_EXECUTION_STAGES = frozenset({"draft", "internal_review", "negotiation", "pending_approval"})
EXECUTABLE_STAGES = frozenset({"pending_signature", "executed", "active", "expiring_soon", "renewed"})

ALLOWED_ENVELOPE_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "not_sent": ("draft", "sent", "voided"),
    "draft": ("sent", "voided"),
    "sent": ("delivered", "signed", "completed", "declined", "voided"),
    "delivered": ("signed", "completed", "declined", "voided"),
    "signed": ("completed", "declined", "voided"),
    "declined": ("draft", "sent", "voided"),
    "voided": ("draft",),
    "completed": (),
}

ALLOWED_ROUND_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "open": ("internal_review", "sent_to_counterparty", "accepted", "rejected", "superseded"),
    "internal_review": ("sent_to_counterparty", "accepted", "rejected", "superseded"),
    "sent_to_counterparty": ("counterparty_response", "accepted", "rejected", "superseded"),
    "counterparty_response": ("internal_review", "accepted", "rejected", "superseded"),
    "accepted": (),
    "rejected": (),
    "superseded": (),
}

ALLOWED_OBLIGATION_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "pending": ("in_progress", "at_risk", "completed", "breached", "waived", "superseded"),
    "in_progress": ("at_risk", "completed", "breached", "waived", "superseded"),
    "at_risk": ("in_progress", "completed", "breached", "waived", "superseded"),
    "breached": ("in_progress", "completed", "waived", "superseded"),
    "completed": (),
    "waived": (),
    "superseded": (),
}

SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}


def validate_safe_http_url(url: str) -> str:
    """Validate that a non-empty URL uses only http or https with a non-empty host."""
    raw = (url or "").strip()
    if not raw:
        return ""
    if any(unicodedata.category(ch) in ("Cc", "Cf") for ch in raw):
        raise ValidationError("URL must not contain control or invisible formatting characters.")
    if raw.startswith("//") or "\\" in raw:
        raise ValidationError("URL must be an absolute http:// or https:// address.")
    parts = urlsplit(raw)
    if parts.scheme.lower() not in ALLOWED_HTTP_SCHEMES:
        raise ValidationError("Only http:// and https:// URLs are permitted.")
    if parts.username is not None or parts.password is not None:
        raise ValidationError("URL must not include embedded credentials.")
    try:
        hostname = parts.hostname
    except ValueError:
        raise ValidationError("URL contains an invalid host name.")
    if not parts.netloc or not hostname:
        raise ValidationError("URL must include a valid host name.")
    return raw


def csv_safe(val) -> str:
    """Neutralize spreadsheet formula injection characters in CSV exports."""
    if val is None:
        return ""
    text = str(val)
    stripped = "".join(ch for ch in text if unicodedata.category(ch) != "Cf").lstrip()
    if text.startswith(("\t", "\r", "\n")) or stripped.startswith(("=", "+", "-", "@", "|")):
        return "'" + text
    return text


def validate_no_cycle(
    instance,
    parent_field: str,
    *,
    label: str = "record",
    max_depth: int = MAX_CYCLE_DEPTH,
) -> None:
    """Prevent self-parenting, cross-tenant parents, cycles, and excessive hierarchy depth."""
    parent_id = getattr(instance, f"{parent_field}_id", None)
    if parent_id is None:
        return
    if instance.pk is not None and parent_id == instance.pk:
        raise ValidationError({parent_field: f"A {label} cannot be its own parent."})

    instance_tenant_id = getattr(instance, "tenant_id", None)
    model_cls = type(instance)
    fk_col = f"{parent_field}_id"
    seen = {instance.pk} if instance.pk is not None else set()
    next_id = parent_id
    steps = 0
    while next_id is not None:
        row = model_cls.objects.filter(pk=next_id).values_list("pk", "tenant_id", fk_col).first()
        if row is None:
            break
        node_pk, node_tenant_id, next_parent_id = row
        if instance_tenant_id is not None and node_tenant_id != instance_tenant_id:
            raise ValidationError({parent_field: f"Parent {label} belongs to another workspace."})
        if node_pk in seen:
            raise ValidationError({parent_field: f"Hierarchy cycle detected on {label}."})
        seen.add(node_pk)
        steps += 1
        if steps > max_depth:
            raise ValidationError({parent_field: f"Hierarchy exceeds maximum depth of {max_depth}."})
        next_id = next_parent_id


def _to_finite_decimal(value) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    raw = str(value).strip()
    if len(raw) > MAX_DECIMAL_STR_LEN:
        return None
    try:
        dec = Decimal(raw)
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not dec.is_finite() or abs(dec) > MAX_DECIMAL_MAGNITUDE:
        return None
    return dec


def validate_deviation_triggers(triggers) -> tuple[bool, list[str]]:
    """Validate safe, declarative playbook deviation triggers (zero regex or eval)."""
    if triggers is None or triggers == {}:
        return True, []
    if not isinstance(triggers, dict):
        return False, ["Deviation triggers must be a JSON object."]

    errors: list[str] = []
    unknown = set(triggers.keys()) - ALLOWED_TRIGGER_KEYS
    if unknown:
        errors.append(f"Unsupported trigger keys: {', '.join(sorted(unknown))}.")

    if "forbidden_terms" in triggers:
        terms = triggers["forbidden_terms"]
        if not isinstance(terms, list):
            errors.append("forbidden_terms must be a list of non-empty strings.")
        elif len(terms) > MAX_TRIGGER_ITEMS:
            errors.append(f"forbidden_terms cannot exceed {MAX_TRIGGER_ITEMS} items.")
        else:
            for item in terms:
                if not isinstance(item, str) or not item.strip() or len(item) > MAX_TRIGGER_STRING_LEN:
                    errors.append(
                        f"Each forbidden term must be a non-empty string up to {MAX_TRIGGER_STRING_LEN} chars."
                    )
                    break

    if "required_jurisdictions" in triggers:
        jurs = triggers["required_jurisdictions"]
        if not isinstance(jurs, list):
            errors.append("required_jurisdictions must be a list of non-empty strings.")
        elif len(jurs) > MAX_TRIGGER_ITEMS:
            errors.append(f"required_jurisdictions cannot exceed {MAX_TRIGGER_ITEMS} items.")
        else:
            for item in jurs:
                if not isinstance(item, str) or not item.strip() or len(item) > MAX_TRIGGER_STRING_LEN:
                    errors.append(
                        f"Each required jurisdiction must be a non-empty string up to {MAX_TRIGGER_STRING_LEN} chars."
                    )
                    break

    if "numeric_thresholds" in triggers:
        thresholds = triggers["numeric_thresholds"]
        if not isinstance(thresholds, list):
            errors.append("numeric_thresholds must be a list of threshold objects.")
        elif len(thresholds) > MAX_TRIGGER_ITEMS:
            errors.append(f"numeric_thresholds cannot exceed {MAX_TRIGGER_ITEMS} items.")
        else:
            for idx, rule in enumerate(thresholds, start=1):
                if not isinstance(rule, dict):
                    errors.append(f"numeric_thresholds[{idx}] must be an object.")
                    continue
                metric = rule.get("metric")
                op = rule.get("operator")
                val = _to_finite_decimal(rule.get("value"))
                if not isinstance(metric, str) or not metric.strip() or len(metric) > 80:
                    errors.append(f"numeric_thresholds[{idx}].metric must be a non-empty string (<= 80 chars).")
                if not isinstance(op, str) or op not in SUPPORTED_THRESHOLD_OPS:
                    errors.append(
                        f"numeric_thresholds[{idx}].operator must be one of: {', '.join(sorted(SUPPORTED_THRESHOLD_OPS))}."
                    )
                if val is None:
                    errors.append(f"numeric_thresholds[{idx}].value must be a finite number.")
                if "label" in rule and (
                    not isinstance(rule["label"], str) or len(rule["label"]) > MAX_TRIGGER_STRING_LEN
                ):
                    errors.append(
                        f"numeric_thresholds[{idx}].label must be a string up to {MAX_TRIGGER_STRING_LEN} chars."
                    )

    if "requires_escalation_on_deviation" in triggers and not isinstance(
        triggers["requires_escalation_on_deviation"], bool
    ):
        errors.append("requires_escalation_on_deviation must be a boolean.")

    return len(errors) == 0, errors


def _bump_severity(current: str, candidate: str) -> str:
    return candidate if SEVERITY_RANK.get(candidate, 0) > SEVERITY_RANK.get(current, 0) else current


def _compare_decimal(actual: Decimal, op: str, threshold: Decimal) -> bool:
    if op == "gt":
        return actual > threshold
    if op == "gte":
        return actual >= threshold
    if op == "lt":
        return actual < threshold
    if op == "lte":
        return actual <= threshold
    return False


def evaluate_deviation_triggers(clause, text: str, context: dict | None = None) -> dict:
    """Evaluate clause deviation rules deterministically (substring + numeric comparisons only)."""
    triggers = getattr(clause, "deviation_triggers", None) or {}
    if not isinstance(triggers, dict):
        triggers = {}
    ctx = context if isinstance(context, dict) else {}
    lowered_text = (text or "").lower()
    flags: list[dict] = []
    severity = "low"

    for term in triggers.get("forbidden_terms") or []:
        if isinstance(term, str) and term.strip() and term.strip().lower() in lowered_text:
            flags.append(
                {
                    "kind": "forbidden_term",
                    "severity": "high",
                    "detail": f"Forbidden term detected: {term.strip()}",
                }
            )
            severity = _bump_severity(severity, "high")

    req_jurs = triggers.get("required_jurisdictions") or []
    if isinstance(req_jurs, list) and req_jurs:
        normalized = {j.strip().upper() for j in req_jurs if isinstance(j, str) and j.strip()}
        actual_jur = str(ctx.get("jurisdiction") or "").strip().upper()
        if normalized and actual_jur and actual_jur not in normalized:
            flags.append(
                {
                    "kind": "jurisdiction_mismatch",
                    "severity": "medium",
                    "detail": f"Jurisdiction '{actual_jur}' outside allowed set: {', '.join(sorted(normalized))}",
                }
            )
            severity = _bump_severity(severity, "medium")

    for rule in triggers.get("numeric_thresholds") or []:
        if not isinstance(rule, dict):
            continue
        metric = rule.get("metric")
        op = rule.get("operator")
        threshold = _to_finite_decimal(rule.get("value"))
        if not isinstance(metric, str) or not isinstance(op, str) or op not in SUPPORTED_THRESHOLD_OPS or threshold is None:
            continue
        if metric not in ctx:
            continue
        actual = _to_finite_decimal(ctx.get(metric))
        if actual is None:
            continue
        if _compare_decimal(actual, op, threshold):
            label = str(rule.get("label") or f"{metric} {op} {threshold}")
            flags.append(
                {
                    "kind": "numeric_threshold",
                    "severity": "high",
                    "detail": f"Threshold breached ({label}): actual={actual}",
                }
            )
            severity = _bump_severity(severity, "high")

    if getattr(clause, "is_mandatory", False) and ctx.get("clause_missing") is True:
        flags.append(
            {
                "kind": "mandatory_missing",
                "severity": "critical",
                "detail": f"Mandatory clause {getattr(clause, 'code', '')} is missing.",
            }
        )
        severity = _bump_severity(severity, "critical")

    triggered = len(flags) > 0
    requires_escalation = triggered and bool(
        triggers.get("requires_escalation_on_deviation", False)
        or getattr(clause, "escalation_role_id", None) is not None
        or SEVERITY_RANK.get(severity, 0) >= SEVERITY_RANK["high"]
    )
    return {
        "triggered": triggered,
        "severity": severity,
        "flags": flags,
        "requires_escalation": requires_escalation,
    }


def compute_redline_diff(baseline_text: str, proposed_text: str) -> dict:
    """Compute bounded unified diff stats between baseline and proposed contract text."""
    base_raw = baseline_text or ""
    prop_raw = proposed_text or ""
    truncated = len(base_raw) > MAX_DIFF_CHARS or len(prop_raw) > MAX_DIFF_CHARS
    base_clipped = base_raw[:MAX_DIFF_CHARS]
    prop_clipped = prop_raw[:MAX_DIFF_CHARS]

    base_lines_all = base_clipped.splitlines()
    prop_lines_all = prop_clipped.splitlines()
    if len(base_lines_all) > MAX_DIFF_INPUT_LINES or len(prop_lines_all) > MAX_DIFF_INPUT_LINES:
        truncated = True
    base_lines = base_lines_all[:MAX_DIFF_INPUT_LINES]
    prop_lines = prop_lines_all[:MAX_DIFF_INPUT_LINES]
    diff_iter = difflib.unified_diff(
        base_lines,
        prop_lines,
        fromfile="baseline",
        tofile="proposed",
        lineterm="",
    )
    diff_lines: list[str] = []
    added = 0
    removed = 0
    for line in diff_iter:
        if len(diff_lines) >= MAX_DIFF_LINES:
            truncated = True
            break
        diff_lines.append(line)
        if line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1

    similarity_pct: float | None
    if len(base_clipped) <= MAX_SIMILARITY_CHARS and len(prop_clipped) <= MAX_SIMILARITY_CHARS:
        if not base_clipped and not prop_clipped:
            similarity_pct = 100.0
        else:
            similarity_pct = round(difflib.SequenceMatcher(None, base_clipped, prop_clipped).ratio() * 100, 1)
    else:
        similarity_pct = None

    return {
        "diff_text": "\n".join(diff_lines),
        "added_lines": added,
        "removed_lines": removed,
        "similarity_pct": similarity_pct,
        "truncated": truncated,
    }


def render_safe_tokens(
    template_text: str,
    tokens: dict | None = None,
    *,
    escape_html: bool = False,
    max_chars: int = MAX_ASSEMBLED_CHARS,
) -> str:
    """Replace {{token}} placeholders via regex lookup only with bounded expansion."""
    source = template_text or ""
    mapping = tokens if isinstance(tokens, dict) else {}
    parts: list[str] = []
    total = 0
    cursor = 0
    for match in TOKEN_RE.finditer(source):
        chunk = source[cursor : match.start()]
        if chunk:
            parts.append(chunk)
            total += len(chunk)
            if total > max_chars:
                break
        key = match.group(1)
        if key in mapping and mapping[key] is not None:
            val = str(mapping[key])
            if escape_html:
                val = escape(val)
            parts.append(val)
            total += len(val)
            if total > max_chars:
                break
        cursor = match.end()
    else:
        tail = source[cursor:]
        if tail:
            parts.append(tail)
    result = "".join(parts)
    if len(result) > max_chars:
        return result[:max_chars]
    return result


def assemble_contract_text(
    template,
    clause_selections: list[dict],
    tokens: dict | None = None,
    *,
    escape_html: bool = False,
) -> dict:
    """Deterministically assemble a contract from an optional template + selected clauses."""
    sections: list[str] = []
    if template is not None and getattr(template, "content", ""):
        sections.append(render_safe_tokens(template.content, tokens, escape_html=escape_html))

    snapshot: list[dict] = []
    missing_clauses: list[str] = []

    for idx, sel in enumerate(clause_selections or [], start=1):
        clause = sel.get("clause")
        tier = sel.get("tier") or "preferred"
        if tier not in ALLOWED_CLAUSE_TIERS:
            tier = "preferred"
        if clause is None:
            continue
        raw_text = clause.get_position_text(tier)
        if not (raw_text or "").strip():
            missing_clauses.append(clause.code)
        rendered_clause = render_safe_tokens(raw_text, tokens, escape_html=escape_html)
        if rendered_clause.strip():
            sections.append(f"{idx}. {clause.title} [{clause.code} v{clause.version} — {tier}]\n{rendered_clause}")
        snapshot.append(
            {
                "clause_id": clause.pk,
                "number": clause.number,
                "code": clause.code,
                "title": clause.title,
                "version": clause.version,
                "tier": tier,
                "text_excerpt": (raw_text or "")[:240],
            }
        )

    assembled = "\n\n".join(part for part in sections if part is not None)
    truncated = len(assembled) > MAX_ASSEMBLED_CHARS
    if truncated:
        assembled = assembled[:MAX_ASSEMBLED_CHARS]

    return {
        "assembled_text": assembled,
        "selected_clauses_json": snapshot,
        "missing_clauses": missing_clauses,
        "truncated": truncated,
    }


def compute_notice_deadline(
    expiration_date: date | None,
    renewal_notice_days: int | None,
    *,
    term_type: str | None = None,
) -> date | None:
    """Return notice deadline before expiration, or None when absent or evergreen."""
    if expiration_date is None or renewal_notice_days is None or term_type == "evergreen":
        return None
    try:
        days = max(0, min(int(renewal_notice_days), MAX_NOTICE_DAYS))
        return expiration_date - timedelta(days=days)
    except (ValueError, TypeError, OverflowError):
        return None


def compute_alert_trigger_date(due_date: date | None, notice_lead_days: int | None) -> date | None:
    """Return alert trigger date before obligation due date, or None when absent."""
    if due_date is None or notice_lead_days is None:
        return None
    try:
        days = max(0, min(int(notice_lead_days), MAX_NOTICE_DAYS))
        return due_date - timedelta(days=days)
    except (ValueError, TypeError, OverflowError):
        return None


def compute_turnaround_hours(opened_at, responded_at) -> Decimal | None:
    """Compute elapsed hours between opened_at and responded_at (NULL != 0)."""
    if opened_at is None or responded_at is None or responded_at < opened_at:
        return None
    seconds = Decimal(str((responded_at - opened_at).total_seconds()))
    return (seconds / Decimal("3600")).quantize(Decimal("0.01"))


def risk_tier_from_score(score: int) -> str:
    """Map deterministic 0..100 risk score to risk tier."""
    if score >= 75:
        return "critical"
    if score >= 50:
        return "high"
    if score >= 25:
        return "medium"
    return "low"


def recompute_contract_risk(contract, *, save: bool = True) -> tuple[int, str]:
    """Recompute deterministic risk_score (0..100) and risk_tier from child records."""
    if not getattr(contract, "pk", None):
        contract.risk_score = 0
        contract.risk_tier = "low"
        return 0, "low"

    today = timezone.localdate()
    rnd_agg = contract.negotiation_rounds.exclude(status__in=("superseded", "rejected")).aggregate(
        walk_away=Count("id", filter=Q(playbook_position_used="walk_away_breach")),
        custom_dev=Count("id", filter=Q(playbook_position_used="custom_deviation")),
        fb2=Count("id", filter=Q(playbook_position_used="fallback_tier_2")),
        crit_risk=Count("id", filter=Q(deviation_risk="critical")),
        high_risk=Count("id", filter=Q(deviation_risk="high")),
    )
    obl_agg = contract.obligations.exclude(status__in=("completed", "waived", "superseded")).aggregate(
        breached=Count("id", filter=Q(status="breached")),
        at_risk=Count("id", filter=Q(status="at_risk")),
        overdue=Count("id", filter=Q(status__in=("pending", "in_progress"), due_date__lt=today)),
        crit_risk=Count("id", filter=Q(risk_level="critical")),
    )

    total = (
        rnd_agg["walk_away"] * 35
        + rnd_agg["custom_dev"] * 15
        + rnd_agg["fb2"] * 8
        + rnd_agg["crit_risk"] * 20
        + rnd_agg["high_risk"] * 10
        + obl_agg["breached"] * 30
        + obl_agg["at_risk"] * 12
        + obl_agg["overdue"] * 10
        + obl_agg["crit_risk"] * 15
    )

    score = min(100, total)
    tier = risk_tier_from_score(score)
    unchanged = contract.risk_score == score and contract.risk_tier == tier
    contract.risk_score = score
    contract.risk_tier = tier
    if save and not unchanged:
        contract.save(update_fields=["risk_score", "risk_tier", "updated_at"])
    return score, tier


def transition_contract_stage(
    contract,
    target_stage: str,
    *,
    actor=None,
    reason: str = "",
    save: bool = True,
):
    """Validate and apply a lifecycle_stage transition with one-time milestone timestamping."""
    allowed = ALLOWED_STAGE_TRANSITIONS.get(contract.lifecycle_stage, ())
    if target_stage not in allowed:
        raise ValidationError(
            f"Cannot transition contract from '{contract.lifecycle_stage}' to '{target_stage}'."
        )

    now = timezone.now()
    update_fields = ["lifecycle_stage", "updated_at"]
    contract.lifecycle_stage = target_stage

    timestamp_map = {
        "internal_review": "submitted_for_review_at",
        "negotiation": "negotiation_started_at",
        "pending_signature": "approved_at",
        "executed": "executed_at",
        "terminated": "terminated_at",
    }
    ts_field = timestamp_map.get(target_stage)
    if ts_field and getattr(contract, ts_field) is None:
        setattr(contract, ts_field, now)
        update_fields.append(ts_field)

    if target_stage == "terminated" and reason.strip():
        contract.termination_reason = reason.strip()
        update_fields.append("termination_reason")

    if save and contract.pk:
        contract.save(update_fields=update_fields)
    return contract


def contract_deletion_block_reason(tenant, contract) -> str | None:
    """Return a human-readable block reason when a contract or its children cannot be deleted."""
    if contract.lifecycle_stage in IMMUTABLE_CONTRACT_STAGES:
        return (
            f"Contract {contract.number} is in immutable stage "
            f"'{contract.get_lifecycle_stage_display()}' and records under it cannot be deleted."
        )
    doc_ids = [did for did in (contract.document_id, contract.certificate_document_id) if did]
    if doc_ids:
        from apps.documents.models.RecordsManagement.DocumentLegalHolds import DocumentLegalHold
        from apps.documents.models.RecordsManagement.RecordDeclarations import RecordDeclaration

        if DocumentLegalHold.objects.filter(
            tenant=tenant, document_id__in=doc_ids, is_active=True
        ).exists():
            return (
                f"Contract {contract.number} is linked to a document under an active legal hold "
                "and cannot be deleted."
            )
        if RecordDeclaration.objects.filter(
            tenant=tenant, document_id__in=doc_ids, is_locked=True
        ).exists():
            return (
                f"Contract {contract.number} is linked to a locked record declaration "
                "and cannot be deleted."
            )
    return None
