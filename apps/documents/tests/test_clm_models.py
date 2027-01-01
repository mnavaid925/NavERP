"""Unit tests for Sub-module 13.16 Contract Lifecycle Management (CLM) models & services."""

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import Role
from apps.core.models import OrgUnit, Party
from apps.documents.models import (
    ClmClause,
    ClmContract,
    ClmNegotiationRound,
    ClmObligation,
    Document,
    DocumentApprovalWorkflow,
    DocumentAuditTrail,
    DocumentDraft,
    DocumentExternalConnector,
    DocumentLegalHold,
    DocumentReviewComment,
    DocumentShare,
    DocumentTask,
    DocumentTemplate,
    DocumentVersion,
    ElectronicForm,
    ElectronicFormSubmission,
    RecordDeclaration,
    RetentionSchedule,
    TemplateSection,
)
from apps.documents.services.contract_lifecycle import (
    MAX_ASSEMBLED_CHARS,
    MAX_CYCLE_DEPTH,
    MAX_DECIMAL_MAGNITUDE,
    MAX_DECIMAL_STR_LEN,
    MAX_DIFF_CHARS,
    MAX_DIFF_INPUT_LINES,
    MAX_DIFF_LINES,
    MAX_NOTICE_DAYS,
    MAX_SIMILARITY_CHARS,
    MAX_TRIGGER_ITEMS,
    MAX_TRIGGER_STRING_LEN,
    _to_finite_decimal,
    assemble_contract_text,
    compute_alert_trigger_date,
    compute_notice_deadline,
    compute_redline_diff,
    compute_turnaround_hours,
    contract_deletion_block_reason,
    csv_safe,
    evaluate_deviation_triggers,
    recompute_contract_risk,
    render_safe_tokens,
    risk_tier_from_score,
    transition_contract_stage,
    validate_deviation_triggers,
    validate_no_cycle,
    validate_safe_http_url,
)

pytestmark = pytest.mark.django_db

_clm_valid_badges = frozenset(
    {
        "badge-green",
        "badge-red",
        "badge-amber",
        "badge-info",
        "badge-muted",
        "badge-slate",
    }
)

_clm_expected_contract_audit_keys = (
    "contract_created",
    "contract_assembled",
    "contract_stage_changed",
    "contract_redline_added",
    "contract_sent_for_sign",
    "contract_executed",
    "contract_obligation_done",
    "contract_obligation_breach",
)


def _clm_make_clause(tenant, owner, code="CLM-TST-01", **kwargs):
    """Create and validate a ClmClause in the specified tenant."""
    defaults = {
        "tenant": tenant,
        "code": code,
        "title": f"Clause {code}",
        "category": "other",
        "preferred_text": "Standard legal clause text.",
        "risk_level": "low",
        "status": "draft",
        "owner": owner,
    }
    defaults.update(kwargs)
    obj = ClmClause(**defaults)
    obj.full_clean()
    obj.save()
    return obj


def _clm_make_contract(tenant, owner, counterparty, **kwargs):
    """Create and validate a ClmContract in the specified tenant."""
    today = timezone.localdate()
    defaults = {
        "tenant": tenant,
        "title": "Test Master Agreement",
        "contract_type": "msa",
        "direction": "buy_side",
        "lifecycle_stage": "draft",
        "effective_date": today,
        "expiration_date": today + timedelta(days=365),
        "counterparty": counterparty,
        "owner": owner,
    }
    defaults.update(kwargs)
    obj = ClmContract(**defaults)
    obj.full_clean()
    obj.save()
    return obj


def _clm_make_round(tenant, contract, **kwargs):
    """Create and validate a ClmNegotiationRound on the given contract."""
    defaults = {
        "tenant": tenant,
        "contract": contract,
        "title": "Test Redline Round",
        "party_turn": "internal",
        "playbook_position_used": "standard",
        "deviation_risk": "low",
        "baseline_text": "Baseline line one.",
        "proposed_text": "Proposed line one.",
        "status": "open",
    }
    defaults.update(kwargs)
    obj = ClmNegotiationRound(**defaults)
    obj.full_clean()
    obj.save()
    return obj


def _clm_make_obligation(tenant, contract, **kwargs):
    """Create and validate a ClmObligation on the given contract."""
    defaults = {
        "tenant": tenant,
        "contract": contract,
        "title": "Test Obligation",
        "obligation_type": "deliverable",
        "responsible_party": "internal",
        "frequency": "one_time",
        "due_date": timezone.localdate() + timedelta(days=30),
        "notice_lead_days": 15,
        "risk_level": "low",
        "status": "pending",
    }
    defaults.update(kwargs)
    obj = ClmObligation(**defaults)
    obj.full_clean()
    obj.save()
    return obj


def _clm_make_doc_and_version(tenant, owner, title="CLM Test Doc", extracted_text="Baseline text."):
    """Create a Document and matching DocumentVersion for the given tenant."""
    doc = Document.objects.create(
        tenant=tenant,
        title=title,
        document_type="contract",
        classification="confidential",
        status="draft",
        owner=owner,
    )
    ver = DocumentVersion.objects.create(
        tenant=tenant,
        document=doc,
        version_label="1.0.0",
        major_number=1,
        minor_number=0,
        patch_number=0,
        version_type="major",
        status="approved",
        is_official=True,
        extracted_text=extracted_text,
        author=owner,
    )
    return doc, ver


def _clm_assert_choice_max_lengths(model_cls):
    """Assert every CharField with choices fits its longest choice key."""
    for field in model_cls._meta.fields:
        if field.choices:
            longest = max(len(str(key)) for key, _ in field.choices)
            assert field.max_length is not None and field.max_length >= longest, (
                f"{model_cls.__name__}.{field.name}: max_length={field.max_length} < longest choice {longest}"
            )


def _clm_assert_badge_map(badge_map, choices):
    """Assert every choice key maps to a valid color-named badge CSS class."""
    keys = {k for k, _ in choices}
    assert keys.issubset(badge_map.keys())
    for key in keys:
        assert badge_map[key] in _clm_valid_badges, f"Invalid badge for {key}: {badge_map[key]}"


# ---------------------------------------------------------------------------
# 1. Core model invariants, numbering, unique constraints, choices, badges
# ---------------------------------------------------------------------------


def test_clm_models_auto_number_prefixes_and_sequences(
    tenant_a, tenant_b, admin_user, admin_b, clm_party, clm_globex_party
):
    c1 = _clm_make_clause(tenant_a, admin_user, code="SEQ-CLS-1")
    c2 = _clm_make_clause(tenant_a, admin_user, code="SEQ-CLS-2")
    cb = _clm_make_clause(tenant_b, admin_b, code="SEQ-CLS-1")
    assert c1.number.startswith("DCLS-")
    assert c2.number.startswith("DCLS-")
    assert c1.number != c2.number
    assert cb.number.startswith("DCLS-")
    assert cb.number == c1.number

    ctr1 = _clm_make_contract(tenant_a, admin_user, clm_party, title="Seq Contract 1")
    ctr2 = _clm_make_contract(tenant_a, admin_user, clm_party, title="Seq Contract 2")
    ctrb = _clm_make_contract(tenant_b, admin_b, clm_globex_party, title="Seq Globex Contract")
    assert ctr1.number.startswith("DCLM-")
    assert ctr2.number.startswith("DCLM-")
    assert ctr1.number != ctr2.number
    assert ctrb.number.startswith("DCLM-")

    r1 = _clm_make_round(tenant_a, ctr1, title="R1")
    r2 = _clm_make_round(tenant_a, ctr1, title="R2")
    rb = _clm_make_round(tenant_b, ctrb, title="RB")
    assert r1.number.startswith("DRED-")
    assert r2.number.startswith("DRED-")
    assert r1.number != r2.number
    assert rb.number.startswith("DRED-")

    o1 = _clm_make_obligation(tenant_a, ctr1, title="O1")
    o2 = _clm_make_obligation(tenant_a, ctr1, title="O2")
    ob = _clm_make_obligation(tenant_b, ctrb, title="OB")
    assert o1.number.startswith("DOBL-")
    assert o2.number.startswith("DOBL-")
    assert o1.number != o2.number
    assert ob.number.startswith("DOBL-")


def test_clm_unique_constraints(
    tenant_a, tenant_b, admin_user, admin_b, clm_clause, clm_contract, clm_party, clm_round, clm_obligation
):
    # ClmClause (tenant, code) unique within tenant, allowed across tenants
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ClmClause.objects.create(
                tenant=tenant_a,
                code=clm_clause.code,
                title="Duplicate Code",
                preferred_text="Text.",
                owner=admin_user,
            )
    other_tenant_clause = _clm_make_clause(tenant_b, admin_b, code=clm_clause.code)
    assert other_tenant_clause.code == clm_clause.code

    # ClmClause (tenant, number)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ClmClause.objects.create(
                tenant=tenant_a,
                number=clm_clause.number,
                code="UNIQ-NUM-CLS",
                title="Dup Num",
                preferred_text="Text.",
                owner=admin_user,
            )

    # ClmContract (tenant, number)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ClmContract.objects.create(
                tenant=tenant_a,
                number=clm_contract.number,
                title="Dup Num Contract",
                counterparty=clm_party,
                owner=admin_user,
            )

    # ClmNegotiationRound (tenant, number) and (tenant, contract, round_number)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ClmNegotiationRound.objects.create(
                tenant=tenant_a,
                number=clm_round.number,
                contract=clm_contract,
                round_number=99,
                title="Dup Num Round",
            )
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ClmNegotiationRound.objects.create(
                tenant=tenant_a,
                contract=clm_contract,
                round_number=clm_round.round_number,
                title="Dup Round Number",
            )
    # Same round_number allowed on a different contract in same tenant
    second_contract = _clm_make_contract(tenant_a, admin_user, clm_party, title="Second Contract")
    other_round = _clm_make_round(tenant_a, second_contract, title="Round 1 on Second")
    assert other_round.round_number == clm_round.round_number == 1

    # ClmObligation (tenant, number)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ClmObligation.objects.create(
                tenant=tenant_a,
                number=clm_obligation.number,
                contract=clm_contract,
                title="Dup Num Obligation",
            )


def test_clm_choice_max_lengths_and_str(clm_clause, clm_contract, clm_round, clm_obligation):
    for model_cls in (ClmClause, ClmContract, ClmNegotiationRound, ClmObligation):
        _clm_assert_choice_max_lengths(model_cls)

    assert str(clm_clause) == f"{clm_clause.number} — {clm_clause.code} ({clm_clause.title})"
    assert str(clm_contract) == f"{clm_contract.number} — {clm_contract.title}"
    assert str(clm_round) == f"{clm_round.number} — Round {clm_round.round_number}: {clm_round.title}"
    assert str(clm_obligation) == f"{clm_obligation.number} — {clm_obligation.title}"


def test_clm_badge_properties_and_fallbacks(clm_clause, clm_contract, clm_round, clm_obligation):
    _clm_assert_badge_map(ClmClause.STATUS_CSS, ClmClause.STATUS_CHOICES)
    _clm_assert_badge_map(ClmClause.RISK_CSS, ClmClause.RISK_LEVEL_CHOICES)
    assert clm_clause.status_badge in _clm_valid_badges
    assert clm_clause.risk_badge in _clm_valid_badges
    clm_clause.status = "nonexistent"
    clm_clause.risk_level = "nonexistent"
    assert clm_clause.status_badge == "badge-slate"
    assert clm_clause.risk_badge == "badge-slate"

    _clm_assert_badge_map(ClmContract.STAGE_CSS, ClmContract.LIFECYCLE_STAGE_CHOICES)
    _clm_assert_badge_map(ClmContract.ENVELOPE_CSS, ClmContract.ENVELOPE_STATUS_CHOICES)
    _clm_assert_badge_map(ClmContract.RISK_CSS, ClmContract.RISK_TIER_CHOICES)
    _clm_assert_badge_map(ClmContract.DIRECTION_CSS, ClmContract.DIRECTION_CHOICES)
    assert clm_contract.stage_badge in _clm_valid_badges
    assert clm_contract.envelope_badge in _clm_valid_badges
    assert clm_contract.risk_badge in _clm_valid_badges
    assert clm_contract.direction_badge in _clm_valid_badges
    clm_contract.lifecycle_stage = "unknown"
    clm_contract.external_envelope_status = "unknown"
    clm_contract.risk_tier = "unknown"
    clm_contract.direction = "unknown"
    assert clm_contract.stage_badge == "badge-slate"
    assert clm_contract.envelope_badge == "badge-slate"
    assert clm_contract.risk_badge == "badge-slate"
    assert clm_contract.direction_badge == "badge-slate"

    _clm_assert_badge_map(ClmNegotiationRound.STATUS_CSS, ClmNegotiationRound.STATUS_CHOICES)
    _clm_assert_badge_map(ClmNegotiationRound.POSITION_CSS, ClmNegotiationRound.PLAYBOOK_POSITION_CHOICES)
    _clm_assert_badge_map(ClmNegotiationRound.RISK_CSS, ClmNegotiationRound.RISK_LEVEL_CHOICES)
    assert clm_round.status_badge in _clm_valid_badges
    assert clm_round.position_badge in _clm_valid_badges
    assert clm_round.risk_badge in _clm_valid_badges
    clm_round.status = "unknown"
    clm_round.playbook_position_used = "unknown"
    clm_round.deviation_risk = "unknown"
    assert clm_round.status_badge == "badge-slate"
    assert clm_round.position_badge == "badge-slate"
    assert clm_round.risk_badge == "badge-slate"

    _clm_assert_badge_map(ClmObligation.STATUS_CSS, ClmObligation.STATUS_CHOICES)
    _clm_assert_badge_map(ClmObligation.RISK_CSS, ClmObligation.RISK_LEVEL_CHOICES)
    _clm_assert_badge_map(ClmObligation.TYPE_CSS, ClmObligation.OBLIGATION_TYPE_CHOICES)
    assert clm_obligation.status_badge in _clm_valid_badges
    assert clm_obligation.risk_badge in _clm_valid_badges
    assert clm_obligation.type_badge in _clm_valid_badges
    clm_obligation.status = "unknown"
    clm_obligation.risk_level = "unknown"
    clm_obligation.obligation_type = "unknown"
    assert clm_obligation.status_badge == "badge-slate"
    assert clm_obligation.risk_badge == "badge-slate"
    assert clm_obligation.type_badge == "badge-slate"


def test_clm_additive_shared_choices():
    _clm_assert_choice_max_lengths(DocumentExternalConnector)
    provider_keys = {k for k, _ in DocumentExternalConnector.PROVIDER_CHOICES}
    assert "docusign" in provider_keys
    assert "adobe_sign" in provider_keys
    family_keys = {k for k, _ in DocumentExternalConnector.CONNECTOR_FAMILY_CHOICES}
    assert "esignature" in family_keys
    assert DocumentExternalConnector.FAMILY_CSS["esignature"] in _clm_valid_badges

    _clm_assert_choice_max_lengths(DocumentAuditTrail)
    action_keys = {k for k, _ in DocumentAuditTrail.ACTION_TYPE_CHOICES}
    for key in _clm_expected_contract_audit_keys:
        assert key in action_keys, f"Missing audit action choice: {key}"
        assert key in DocumentAuditTrail.ACTION_TYPE_CSS, f"Missing audit CSS key: {key}"
        assert DocumentAuditTrail.ACTION_TYPE_CSS[key] in _clm_valid_badges


def test_clm_clause_helper_properties(clm_clause, clm_approved_clause):
    assert clm_clause.has_fallbacks is False
    assert clm_approved_clause.has_fallbacks is True
    assert clm_approved_clause.get_position_text("preferred") == clm_approved_clause.preferred_text
    assert clm_approved_clause.get_position_text("fallback_tier_1") == clm_approved_clause.fallback_tier_1_text
    assert clm_approved_clause.get_position_text("fallback_tier_2") == clm_approved_clause.fallback_tier_2_text
    assert clm_approved_clause.get_position_text("walk_away") == clm_approved_clause.walk_away_position
    assert clm_approved_clause.get_position_text("invalid_tier") == ""


# ---------------------------------------------------------------------------
# 2. ClmClause validations & bounds
# ---------------------------------------------------------------------------


def test_clm_clause_code_uppercasing_and_regex(tenant_a, admin_user):
    c = _clm_make_clause(tenant_a, admin_user, code="  clm-sub_1.2  ")
    assert c.code == "CLM-SUB_1.2"

    # Direct save() without full_clean() also uppercases/strips code
    c.code = "  lowercase-9  "
    c.save()
    c.refresh_from_db()
    assert c.code == "LOWERCASE-9"

    for bad_code in ("", "   ", "-BAD", "_BAD", ".BAD", "HAS SPACE", "BAD@CODE", "A" * 51):
        invalid = ClmClause(
            tenant=tenant_a,
            code=bad_code,
            title="Bad Code",
            preferred_text="Body.",
            owner=admin_user,
        )
        with pytest.raises(ValidationError) as exc:
            invalid.full_clean()
        assert "code" in exc.value.message_dict


def test_clm_clause_applicable_contract_types_rejects_unhashable_and_invalid(tenant_a, admin_user):
    for bad_types in ("msa", {"msa": True}, ["unknown_type"], [["msa"]], [{}], [123]):
        obj = ClmClause(
            tenant=tenant_a,
            code="BAD-TYPES",
            title="Bad Types",
            preferred_text="Body.",
            applicable_contract_types=bad_types,
            owner=admin_user,
        )
        with pytest.raises(ValidationError) as exc:
            obj.full_clean()
        assert "applicable_contract_types" in exc.value.message_dict

    valid = _clm_make_clause(
        tenant_a,
        admin_user,
        code="GOOD-TYPES",
        applicable_contract_types=["msa", "sow", "nda"],
    )
    assert valid.applicable_contract_types == ["msa", "sow", "nda"]


def test_clm_clause_deviation_triggers_validation(tenant_a, admin_user):
    for bad_triggers in (
        {"regex": ".*unlimited.*"},
        {"forbidden_regex": "(a+)+$"},
        {"forbidden_terms": ["ok", ""]},
        {"requires_escalation_on_deviation": "yes"},
        {"numeric_thresholds": [{"metric": "cap", "operator": "eq", "value": 100}]},
        ["not", "a", "dict"],
    ):
        obj = ClmClause(
            tenant=tenant_a,
            code="BAD-TRIG",
            title="Bad Triggers",
            preferred_text="Body.",
            deviation_triggers=bad_triggers,
            owner=admin_user,
        )
        with pytest.raises(ValidationError) as exc:
            obj.full_clean()
        assert "deviation_triggers" in exc.value.message_dict


def test_clm_clause_parent_clause_self_cycle_and_cross_tenant(
    tenant_a, admin_user, clm_clause, clm_globex_clause
):
    # Self-parent
    clm_clause.parent_clause = clm_clause
    with pytest.raises(ValidationError) as exc:
        clm_clause.full_clean()
    assert "parent_clause" in exc.value.message_dict

    # Cross-tenant parent
    clm_clause.parent_clause = clm_globex_clause
    with pytest.raises(ValidationError) as exc:
        clm_clause.full_clean()
    assert "parent_clause" in exc.value.message_dict

    # 3-node cycle A -> B -> C -> A
    clm_clause.parent_clause = None
    c_b = _clm_make_clause(tenant_a, admin_user, code="CYC-B", parent_clause=clm_clause)
    c_c = _clm_make_clause(tenant_a, admin_user, code="CYC-C", parent_clause=c_b)
    clm_clause.parent_clause = c_c
    with pytest.raises(ValidationError) as exc:
        clm_clause.full_clean()
    assert "parent_clause" in exc.value.message_dict


def test_clm_clause_cross_tenant_fks_rejected(tenant_a, tenant_b, admin_user, admin_b):
    tmpl_b = DocumentTemplate.objects.create(
        tenant=tenant_b,
        name="Globex Template",
        template_type="contract",
        category="legal",
        content="Body",
        owner=admin_b,
    )
    sec_b = TemplateSection.objects.create(
        tenant=tenant_b,
        template=tmpl_b,
        title="Globex Section",
        section_type="boilerplate",
        content="Clause body",
    )
    role_b = Role.objects.create(tenant=tenant_b, name="Globex Legal")

    for fk_field, bad_val in (
        ("template_section", sec_b),
        ("owner", admin_b),
        ("approved_by", admin_b),
        ("escalation_role", role_b),
    ):
        kwargs = {
            "tenant": tenant_a,
            "code": f"XT-{fk_field.upper()}",
            "title": "Cross Tenant Clause",
            "preferred_text": "Body.",
            "owner": admin_user,
        }
        kwargs[fk_field] = bad_val
        obj = ClmClause(**kwargs)
        with pytest.raises(ValidationError) as exc:
            obj.full_clean()
        assert fk_field in exc.value.message_dict


# ---------------------------------------------------------------------------
# 3. ClmContract validations, bounds & properties
# ---------------------------------------------------------------------------


def test_clm_contract_dates_and_numeric_bounds(tenant_a, admin_user, clm_party):
    today = timezone.localdate()

    # Equal dates valid
    same_day = _clm_make_contract(
        tenant_a,
        admin_user,
        clm_party,
        effective_date=today,
        expiration_date=today,
        renewal_notice_days=MAX_NOTICE_DAYS,
        renewal_term_months=1,
        total_contract_value=Decimal("0.00"),
        annual_contract_value=Decimal("0.00"),
    )
    assert same_day.renewal_notice_days == 36500
    assert same_day.renewal_term_months == 1

    # expiration_date < effective_date
    bad_dates = ClmContract(
        tenant=tenant_a,
        title="Bad Dates",
        effective_date=today,
        expiration_date=today - timedelta(days=1),
        counterparty=clm_party,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        bad_dates.full_clean()
    assert "expiration_date" in exc.value.message_dict

    # renewal_notice_days > 36500
    bad_notice = ClmContract(
        tenant=tenant_a,
        title="Bad Notice",
        renewal_notice_days=36501,
        counterparty=clm_party,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        bad_notice.full_clean()
    assert "renewal_notice_days" in exc.value.message_dict

    # renewal_term_months < 1
    bad_term = ClmContract(
        tenant=tenant_a,
        title="Bad Term Months",
        renewal_term_months=0,
        counterparty=clm_party,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        bad_term.full_clean()
    assert "renewal_term_months" in exc.value.message_dict

    # Negative monetary values rejected
    for field in ("total_contract_value", "annual_contract_value"):
        kwargs = {"tenant": tenant_a, "title": "Neg Value", "counterparty": clm_party, "owner": admin_user}
        kwargs[field] = Decimal("-0.01")
        with pytest.raises(ValidationError) as exc:
            ClmContract(**kwargs).full_clean()
        assert field in exc.value.message_dict


def test_clm_contract_connector_url_source_and_currency(
    tenant_a,
    admin_user,
    clm_party,
    clm_esign_connector,
    clm_other_connector,
    clm_currency_usd,
    clm_currency_eur,
):
    # eSignature connector accepted; ERP connector rejected
    ok_ctr = _clm_make_contract(
        tenant_a,
        admin_user,
        clm_party,
        esign_connector=clm_esign_connector,
        currency=clm_currency_eur,
        source_module="procurement",
        source_ref_number="PO-00042",
        external_signing_url="https://sign.example.com/envelopes/123",
    )
    assert ok_ctr.currency == clm_currency_eur
    assert ok_ctr.esign_connector == clm_esign_connector

    # Global currency accepted across tenants (USD also works)
    usd_ctr = _clm_make_contract(tenant_a, admin_user, clm_party, currency=clm_currency_usd)
    assert usd_ctr.currency == clm_currency_usd

    bad_conn = ClmContract(
        tenant=tenant_a,
        title="Wrong Connector Family",
        esign_connector=clm_other_connector,
        counterparty=clm_party,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        bad_conn.full_clean()
    assert "esign_connector" in exc.value.message_dict

    # source_module='none' rejects non-blank source_ref_number
    bad_src = ClmContract(
        tenant=tenant_a,
        title="Orphan Ref",
        source_module="none",
        source_ref_number="SO-001",
        counterparty=clm_party,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        bad_src.full_clean()
    assert "source_ref_number" in exc.value.message_dict

    # Unsafe signing URL rejected
    bad_url = ClmContract(
        tenant=tenant_a,
        title="Bad URL",
        external_signing_url="javascript:alert(1)",
        counterparty=clm_party,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        bad_url.full_clean()
    assert "external_signing_url" in exc.value.message_dict

    # Non-list selected_clauses_json rejected
    bad_sel = ClmContract(
        tenant=tenant_a,
        title="Bad Snapshot",
        selected_clauses_json={"clause": "invalid"},
        counterparty=clm_party,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        bad_sel.full_clean()
    assert "selected_clauses_json" in exc.value.message_dict


def test_clm_contract_active_version_and_workflow_document_consistency(
    tenant_a, admin_user, clm_party, clm_document, clm_document_version, approval_workflow
):
    other_doc, other_ver = _clm_make_doc_and_version(tenant_a, admin_user, title="Other Contract Doc")
    other_wf = DocumentApprovalWorkflow.objects.create(
        tenant=tenant_a,
        document=other_doc,
        version=other_ver,
        title="Other Doc Workflow",
        workflow_type="serial",
        status="pending",
        initiator=admin_user,
    )

    # active_version set without document
    no_doc_ver = ClmContract(
        tenant=tenant_a,
        title="No Doc Ver",
        document=None,
        active_version=clm_document_version,
        counterparty=clm_party,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        no_doc_ver.full_clean()
    assert "active_version" in exc.value.message_dict

    # active_version belongs to another document
    mismatch_ver = ClmContract(
        tenant=tenant_a,
        title="Mismatch Ver",
        document=clm_document,
        active_version=other_ver,
        counterparty=clm_party,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        mismatch_ver.full_clean()
    assert "active_version" in exc.value.message_dict

    # approval_workflow set without document
    no_doc_wf = ClmContract(
        tenant=tenant_a,
        title="No Doc WF",
        document=None,
        approval_workflow=other_wf,
        counterparty=clm_party,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        no_doc_wf.full_clean()
    assert "approval_workflow" in exc.value.message_dict

    # approval_workflow belongs to another document
    mismatch_wf = ClmContract(
        tenant=tenant_a,
        title="Mismatch WF",
        document=clm_document,
        approval_workflow=other_wf,
        counterparty=clm_party,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        mismatch_wf.full_clean()
    assert "approval_workflow" in exc.value.message_dict

    # Matching document + active_version + approval_workflow succeeds
    matched_wf = DocumentApprovalWorkflow.objects.create(
        tenant=tenant_a,
        document=clm_document,
        version=clm_document_version,
        title="Matched Doc Workflow",
        workflow_type="serial",
        status="pending",
        initiator=admin_user,
    )
    ok_ctr = _clm_make_contract(
        tenant_a,
        admin_user,
        clm_party,
        document=clm_document,
        active_version=clm_document_version,
        approval_workflow=matched_wf,
    )
    assert ok_ctr.active_version == clm_document_version
    assert ok_ctr.approval_workflow == matched_wf
    assert approval_workflow.document_id != clm_document.id


def test_clm_contract_parent_cycle_and_cross_tenant_fks(
    tenant_a, tenant_b, admin_user, admin_b, clm_contract, clm_globex_contract, clm_globex_party, clm_party
):
    # Self-parent
    clm_contract.parent_contract = clm_contract
    with pytest.raises(ValidationError) as exc:
        clm_contract.full_clean()
    assert "parent_contract" in exc.value.message_dict

    # Cross-tenant parent
    clm_contract.parent_contract = clm_globex_contract
    with pytest.raises(ValidationError) as exc:
        clm_contract.full_clean()
    assert "parent_contract" in exc.value.message_dict

    # Cycle A -> B -> A
    clm_contract.parent_contract = None
    child = _clm_make_contract(tenant_a, admin_user, clm_party, title="Child", parent_contract=clm_contract)
    clm_contract.parent_contract = child
    with pytest.raises(ValidationError) as exc:
        clm_contract.full_clean()
    assert "parent_contract" in exc.value.message_dict
    clm_contract.parent_contract = None

    # Cross-tenant related objects
    org_b = OrgUnit.objects.create(tenant=tenant_b, name="Globex Legal", kind="department")
    doc_b, ver_b = _clm_make_doc_and_version(tenant_b, admin_b, title="Globex Doc")
    tmpl_b = DocumentTemplate.objects.create(
        tenant=tenant_b, name="Globex T", template_type="contract", category="legal", content="x", owner=admin_b
    )
    draft_b = DocumentDraft.objects.create(
        tenant=tenant_b, title="Globex Draft", document_type="contract", content="x", author=admin_b
    )
    form_b = ElectronicForm.objects.create(
        tenant=tenant_b, title="Globex Form", category="intake", status="draft", owner=admin_b
    )
    sub_b = ElectronicFormSubmission.objects.create(
        tenant=tenant_b, form=form_b, submitter_user=admin_b, status="submitted"
    )
    conn_b = DocumentExternalConnector.objects.create(
        tenant=tenant_b,
        name="Globex DocuSign",
        connector_family="esignature",
        provider="docusign",
        owner=admin_b,
    )
    from apps.accounting.models import PaymentTerm

    pay_b = PaymentTerm.objects.create(tenant=tenant_b, name="Globex Net 45", days_due=45, is_active=True)

    for fk_field, bad_val in (
        ("counterparty", clm_globex_party),
        ("owner", admin_b),
        ("legal_counsel", admin_b),
        ("org_unit", org_b),
        ("document", doc_b),
        ("certificate_document", doc_b),
        ("template", tmpl_b),
        ("draft", draft_b),
        ("intake_submission", sub_b),
        ("esign_connector", conn_b),
        ("payment_term", pay_b),
    ):
        kwargs = {
            "tenant": tenant_a,
            "title": f"XT {fk_field}",
            "counterparty": clm_party,
            "owner": admin_user,
        }
        kwargs[fk_field] = bad_val
        with pytest.raises(ValidationError) as exc:
            ClmContract(**kwargs).full_clean()
        assert fk_field in exc.value.message_dict

    assert ver_b.document_id == doc_b.id


def test_clm_contract_notice_deadline_and_date_properties(tenant_a, admin_user, clm_party):
    today = timezone.localdate()

    # Evergreen yields notice_deadline = None even with expiration_date set
    evergreen = _clm_make_contract(
        tenant_a,
        admin_user,
        clm_party,
        term_type="evergreen",
        expiration_date=today + timedelta(days=20),
        renewal_notice_days=30,
        lifecycle_stage="active",
    )
    assert evergreen.notice_deadline is None
    assert evergreen.in_notice_window is False
    assert evergreen.days_to_expiry == 20
    assert evergreen.is_expiring_soon is True

    # Fixed term inside notice window
    fixed = _clm_make_contract(
        tenant_a,
        admin_user,
        clm_party,
        term_type="fixed",
        expiration_date=today + timedelta(days=10),
        renewal_notice_days=30,
        lifecycle_stage="active",
    )
    assert fixed.notice_deadline == today - timedelta(days=20)
    assert fixed.in_notice_window is True

    # Draft contract is not flagged expiring_soon even within 60 days
    draft_ctr = _clm_make_contract(
        tenant_a,
        admin_user,
        clm_party,
        term_type="fixed",
        expiration_date=today + timedelta(days=10),
        lifecycle_stage="draft",
    )
    assert draft_ctr.is_expiring_soon is False
    assert draft_ctr.cycle_time_days is None

    # Executed contract computes cycle_time_days
    draft_ctr.executed_at = draft_ctr.created_at + timedelta(days=2, hours=12)
    assert draft_ctr.cycle_time_days == Decimal("2.5")

    # Save syncs risk_tier from risk_score
    draft_ctr.risk_score = 80
    draft_ctr.save()
    assert draft_ctr.risk_tier == "critical"


# ---------------------------------------------------------------------------
# 4. ClmNegotiationRound validations, locking, diffing, turnaround
# ---------------------------------------------------------------------------


def test_clm_round_auto_increment_and_parent_lock(tenant_a, clm_contract):
    with patch.object(
        ClmContract.objects,
        "select_for_update",
        wraps=ClmContract.objects.select_for_update,
    ) as spy_lock:
        r1 = _clm_make_round(tenant_a, clm_contract, title="Round One")
        r2 = _clm_make_round(tenant_a, clm_contract, title="Round Two")
        r3 = _clm_make_round(tenant_a, clm_contract, title="Round Three")

    assert [r1.round_number, r2.round_number, r3.round_number] == [1, 2, 3]
    assert spy_lock.call_count == 3


def test_clm_round_responded_at_and_turnaround_hours(tenant_a, clm_contract):
    opened = timezone.now() - timedelta(hours=5)

    # Open round: NULL != 0
    open_rnd = _clm_make_round(tenant_a, clm_contract, opened_at=opened, responded_at=None)
    assert open_rnd.turnaround_hours is None
    assert open_rnd.is_closed is False

    # Responded earlier than opened -> ValidationError
    bad_rnd = ClmNegotiationRound(
        tenant=tenant_a,
        contract=clm_contract,
        title="Time Travel",
        opened_at=opened,
        responded_at=opened - timedelta(minutes=1),
    )
    with pytest.raises(ValidationError) as exc:
        bad_rnd.full_clean()
    assert "responded_at" in exc.value.message_dict

    # Responded at exact same instant -> Decimal("0.00")
    open_rnd.responded_at = opened
    open_rnd.status = "accepted"
    open_rnd.full_clean()
    open_rnd.save()
    assert open_rnd.turnaround_hours == Decimal("0.00")
    assert open_rnd.is_closed is True

    # Responded 2.5 hours later -> Decimal("2.50")
    open_rnd.responded_at = opened + timedelta(hours=2, minutes=30)
    open_rnd.save()
    assert open_rnd.turnaround_hours == Decimal("2.50")


def test_clm_round_cross_document_artifacts_rejected(
    tenant_a, admin_user, clm_party, clm_contract, clm_document, clm_document_version
):
    other_doc, other_ver = _clm_make_doc_and_version(tenant_a, admin_user, title="Foreign Doc")
    other_share = DocumentShare.objects.create(
        tenant=tenant_a,
        document=other_doc,
        share_type="internal_user",
        access_level="view",
        shared_by=admin_user,
    )
    other_wf = DocumentApprovalWorkflow.objects.create(
        tenant=tenant_a,
        document=other_doc,
        version=other_ver,
        title="Foreign WF",
        workflow_type="serial",
        status="pending",
        initiator=admin_user,
    )
    other_comment = DocumentReviewComment.objects.create(
        tenant=tenant_a,
        document=other_doc,
        version=other_ver,
        workflow=other_wf,
        author=admin_user,
        content="Foreign comment",
    )

    for fk_field, bad_obj in (
        ("base_version", other_ver),
        ("revised_version", other_ver),
        ("share", other_share),
        ("approval_workflow", other_wf),
        ("review_comment", other_comment),
    ):
        kwargs = {"tenant": tenant_a, "contract": clm_contract, "title": f"Bad {fk_field}"}
        kwargs[fk_field] = bad_obj
        with pytest.raises(ValidationError) as exc:
            ClmNegotiationRound(**kwargs).full_clean()
        assert fk_field in exc.value.message_dict

    # Contract without document: rejects both single artifact AND mismatched base_version/revised_version (I16)
    unlinked_ctr = _clm_make_contract(tenant_a, admin_user, clm_party, document=None, active_version=None)
    with pytest.raises(ValidationError) as exc:
        ClmNegotiationRound(
            tenant=tenant_a,
            contract=unlinked_ctr,
            title="Unlinked Cross-Doc Pair",
            base_version=clm_document_version,
            revised_version=other_ver,
        ).full_clean()
    assert "revised_version" in exc.value.message_dict
    assert "base_version" in exc.value.message_dict


def test_clm_round_cross_tenant_fks_rejected(
    tenant_a, tenant_b, admin_user, admin_b, clm_contract, clm_globex_contract, clm_globex_clause, clm_globex_party
):
    doc_b, ver_b = _clm_make_doc_and_version(tenant_b, admin_b, title="Globex Round Doc")
    share_b = DocumentShare.objects.create(
        tenant=tenant_b, document=doc_b, share_type="internal_user", access_level="view", shared_by=admin_b
    )
    wf_b = DocumentApprovalWorkflow.objects.create(
        tenant=tenant_b, document=doc_b, version=ver_b, title="G WF", workflow_type="serial", initiator=admin_b
    )
    cmt_b = DocumentReviewComment.objects.create(
        tenant=tenant_b, document=doc_b, version=ver_b, workflow=wf_b, author=admin_b, content="G cmt"
    )

    for fk_field, bad_val in (
        ("contract", clm_globex_contract),
        ("clause", clm_globex_clause),
        ("counterparty_party", clm_globex_party),
        ("submitted_by", admin_b),
        ("decided_by", admin_b),
        ("base_version", ver_b),
        ("revised_version", ver_b),
        ("share", share_b),
        ("approval_workflow", wf_b),
        ("review_comment", cmt_b),
    ):
        kwargs = {"tenant": tenant_a, "contract": clm_contract, "title": f"XT {fk_field}"}
        kwargs[fk_field] = bad_val
        with pytest.raises(ValidationError) as exc:
            ClmNegotiationRound(**kwargs).full_clean()
        assert fk_field in exc.value.message_dict


def test_clm_round_diff_summary_and_update_fields_skip(tenant_a, clm_contract, clm_document, clm_document_version):
    rnd = _clm_make_round(
        tenant_a,
        clm_contract,
        baseline_text="Line A\nLine B",
        proposed_text="Line A\nLine B revised",
    )
    assert "-Line B" in rnd.diff_summary
    assert "+Line B revised" in rnd.diff_summary

    # Skips compute_redline_diff when update_fields excludes text/version/diff_summary fields (I19)
    with patch(
        "apps.documents.models.ContractLifecycle.ClmNegotiationRounds.compute_redline_diff"
    ) as mock_diff:
        rnd.title = "Renamed Round Only"
        rnd.save(update_fields=["title", "updated_at"])
        mock_diff.assert_not_called()

    # Recomputes when proposed_text is in update_fields
    with patch(
        "apps.documents.models.ContractLifecycle.ClmNegotiationRounds.compute_redline_diff",
        wraps=compute_redline_diff,
    ) as spy_diff:
        rnd.proposed_text = "Line A\nLine C"
        rnd.save(update_fields=["proposed_text", "diff_summary", "updated_at"])
        spy_diff.assert_called_once()
    assert "+Line C" in rnd.diff_summary

    # Falls back to base_version.extracted_text when baseline_text is empty
    v2 = DocumentVersion.objects.create(
        tenant=tenant_a,
        document=clm_document,
        version_label="1.1.0",
        major_number=1,
        minor_number=1,
        patch_number=0,
        version_type="minor",
        status="draft",
        extracted_text="Revised extracted version text.",
        author=clm_document.owner,
    )
    ver_rnd = _clm_make_round(
        tenant_a,
        clm_contract,
        baseline_text="",
        proposed_text="",
        base_version=clm_document_version,
        revised_version=v2,
    )
    assert "-Master Services Agreement" in ver_rnd.diff_summary
    assert "+Revised extracted version text." in ver_rnd.diff_summary


# ---------------------------------------------------------------------------
# 5. ClmObligation validations, bounds & properties
# ---------------------------------------------------------------------------


def test_clm_obligation_bounds_and_global_currency(
    tenant_a, clm_contract, clm_currency_usd, clm_currency_eur
):
    ok = _clm_make_obligation(
        tenant_a,
        clm_contract,
        notice_lead_days=MAX_NOTICE_DAYS,
        financial_exposure=Decimal("0.00"),
        currency=clm_currency_eur,
    )
    assert ok.notice_lead_days == 36500
    assert ok.currency == clm_currency_eur

    ok_usd = _clm_make_obligation(tenant_a, clm_contract, currency=clm_currency_usd)
    assert ok_usd.currency == clm_currency_usd

    with pytest.raises(ValidationError) as exc:
        ClmObligation(
            tenant=tenant_a,
            contract=clm_contract,
            title="Excessive Lead",
            notice_lead_days=36501,
        ).full_clean()
    assert "notice_lead_days" in exc.value.message_dict

    with pytest.raises(ValidationError) as exc:
        ClmObligation(
            tenant=tenant_a,
            contract=clm_contract,
            title="Negative Exposure",
            financial_exposure=Decimal("-1.00"),
        ).full_clean()
    assert "financial_exposure" in exc.value.message_dict


def test_clm_obligation_alert_trigger_and_status_properties(tenant_a, clm_contract):
    today = timezone.localdate()

    # None due_date -> alert_trigger_date is None and flags are False
    no_due = _clm_make_obligation(tenant_a, clm_contract, due_date=None, notice_lead_days=15)
    assert no_due.alert_trigger_date is None
    assert no_due.is_overdue is False
    assert no_due.is_due_soon is False
    assert no_due.in_alert_window is False

    # Past due & open
    overdue = _clm_make_obligation(tenant_a, clm_contract, due_date=today - timedelta(days=3), status="pending")
    assert overdue.alert_trigger_date == today - timedelta(days=18)
    assert overdue.is_overdue is True
    assert overdue.is_due_soon is False
    assert overdue.in_alert_window is False

    # Upcoming inside alert window and due soon
    soon = _clm_make_obligation(
        tenant_a, clm_contract, due_date=today + timedelta(days=10), notice_lead_days=15, status="in_progress"
    )
    assert soon.alert_trigger_date == today - timedelta(days=5)
    assert soon.is_overdue is False
    assert soon.is_due_soon is True
    assert soon.in_alert_window is True

    # Completed obligations report False for overdue/due_soon/alert_window
    for closed_status in ("completed", "waived", "superseded"):
        soon.status = closed_status
        assert soon.is_overdue is False
        assert soon.is_due_soon is False
        assert soon.in_alert_window is False


def test_clm_obligation_cross_tenant_fks_rejected(
    tenant_a, tenant_b, admin_b, clm_contract, clm_globex_contract, clm_globex_clause
):
    role_b = Role.objects.create(tenant=tenant_b, name="Globex Obligation Owner")
    org_b = OrgUnit.objects.create(tenant=tenant_b, name="Globex Ops", kind="department")
    doc_b, _ = _clm_make_doc_and_version(tenant_b, admin_b, title="Globex Evidence")
    task_b = DocumentTask.objects.create(
        tenant=tenant_b,
        document=doc_b,
        title="Globex Task",
        task_type="review",
        assigned_by=admin_b,
        assigned_to=admin_b,
    )

    for fk_field, bad_val in (
        ("contract", clm_globex_contract),
        ("clause", clm_globex_clause),
        ("owner", admin_b),
        ("owner_role", role_b),
        ("org_unit", org_b),
        ("completed_by", admin_b),
        ("evidence_document", doc_b),
        ("task", task_b),
    ):
        kwargs = {"tenant": tenant_a, "contract": clm_contract, "title": f"XT {fk_field}"}
        kwargs[fk_field] = bad_val
        with pytest.raises(ValidationError) as exc:
            ClmObligation(**kwargs).full_clean()
        assert fk_field in exc.value.message_dict


# ---------------------------------------------------------------------------
# 6. Service helpers in apps/documents/services/contract_lifecycle.py
# ---------------------------------------------------------------------------


def test_clm_validate_safe_http_url():
    assert validate_safe_http_url("") == ""
    assert validate_safe_http_url("   ") == ""
    assert validate_safe_http_url("https://sign.example.com/env/1?a=b") == "https://sign.example.com/env/1?a=b"
    assert validate_safe_http_url("http://internal.example.local/doc") == "http://internal.example.local/doc"

    bad_urls = (
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "ftp://files.example.com/doc.pdf",
        "//evil.example.com/path",
        "https://example.com\\path",
        "https://user:pass@example.com/env",
        "https:///no-host",
        "http://",
        "https://example.com/\x00evil",
        "https://example.com/\r\nSet-Cookie: a=1",
        "https://example.com/\u200bevil",
        "https://example.com/\u202eevil",
    )
    for bad in bad_urls:
        with pytest.raises(ValidationError):
            validate_safe_http_url(bad)


def test_clm_csv_safe():
    assert csv_safe(None) == ""
    assert csv_safe("Standard Contract") == "Standard Contract"
    assert csv_safe(12345) == "12345"

    for dangerous in (
        "=SUM(A1:A2)",
        "+1+1",
        "-100",
        "@cmd|'/c calc'!A0",
        "\tleading_tab",
        "\rleading_cr",
        "\nleading_lf",
        "|pipe_formula",
        "   =SUM(1,2)",
        "\ufeff=1+1",
        "\u200b@SUM(A1)",
        "\u200e+cmd",
    ):
        assert csv_safe(dangerous) == "'" + dangerous


def test_clm_to_finite_decimal():
    assert _to_finite_decimal(0) == Decimal("0")
    assert _to_finite_decimal(1234.56) == Decimal("1234.56")
    assert _to_finite_decimal(Decimal("999.99")) == Decimal("999.99")
    assert _to_finite_decimal("  42.5  ") == Decimal("42.5")
    assert _to_finite_decimal(MAX_DECIMAL_MAGNITUDE) == MAX_DECIMAL_MAGNITUDE

    for bad in (
        True,
        False,
        None,
        "",
        "abc",
        "NaN",
        "sNaN",
        "Infinity",
        "-Infinity",
        float("nan"),
        float("inf"),
        "1" * (MAX_DECIMAL_STR_LEN + 1),
        str(MAX_DECIMAL_MAGNITUDE * 10),
    ):
        assert _to_finite_decimal(bad) is None


def test_clm_validate_and_evaluate_deviation_triggers(clm_approved_clause, tenant_a, admin_user):
    ok, errs = validate_deviation_triggers(None)
    assert ok is True and errs == []
    ok, errs = validate_deviation_triggers({})
    assert ok is True and errs == []
    ok, errs = validate_deviation_triggers(clm_approved_clause.deviation_triggers)
    assert ok is True and errs == []

    bad_cases = (
        ["not-dict"],
        {"unknown_key": True},
        {"forbidden_terms": "not-list"},
        {"forbidden_terms": ["x"] * (MAX_TRIGGER_ITEMS + 1)},
        {"forbidden_terms": ["x" * (MAX_TRIGGER_STRING_LEN + 1)]},
        {"required_jurisdictions": [123]},
        {"required_jurisdictions": ["US"] * (MAX_TRIGGER_ITEMS + 1)},
        {"numeric_thresholds": "not-list"},
        {"numeric_thresholds": ["not-dict"]},
        {"numeric_thresholds": [{"metric": "", "operator": "gt", "value": 1}]},
        {"numeric_thresholds": [{"metric": "val", "operator": [], "value": 1}]},
        {"numeric_thresholds": [{"metric": "val", "operator": {}, "value": 1}]},
        {"numeric_thresholds": [{"metric": "val", "operator": "gt", "value": "NaN"}]},
        {"numeric_thresholds": [{"metric": "val", "operator": "gt", "value": True}]},
        {"numeric_thresholds": [{"metric": "val", "operator": "gt", "value": 10, "label": "x" * 201}]},
        {"requires_escalation_on_deviation": 1},
    )
    for case in bad_cases:
        ok, errs = validate_deviation_triggers(case)
        assert ok is False and len(errs) >= 1, f"Expected rejection for {case!r}"

    # Triggered by forbidden term + jurisdiction mismatch + numeric threshold + mandatory missing
    res = evaluate_deviation_triggers(
        clm_approved_clause,
        "Party grants UNLIMITED LIABILITY.",
        {"jurisdiction": "FR", "contract_value": 900000, "clause_missing": True},
    )
    assert res["triggered"] is True
    assert res["severity"] == "critical"
    assert res["requires_escalation"] is True
    kinds = {f["kind"] for f in res["flags"]}
    assert kinds == {"forbidden_term", "jurisdiction_mismatch", "numeric_threshold", "mandatory_missing"}

    # Clean evaluation
    clean_res = evaluate_deviation_triggers(
        clm_approved_clause,
        "Liability capped at 12 months fees.",
        {"jurisdiction": "us-de", "contract_value": 250000},
    )
    assert clean_res["triggered"] is False
    assert clean_res["severity"] == "low"
    assert clean_res["flags"] == []

    # Unhashable operator in raw dict must not raise TypeError (I14)
    unhash_clause = _clm_make_clause(tenant_a, admin_user, code="UNHASH-OP")
    unhash_clause.deviation_triggers = {
        "numeric_thresholds": [{"metric": "amount", "operator": ["gt"], "value": 100}]
    }
    safe_res = evaluate_deviation_triggers(unhash_clause, "text", {"amount": 500})
    assert safe_res["triggered"] is False


def test_clm_compute_redline_diff_and_bounds():
    empty_res = compute_redline_diff("", "")
    assert empty_res["diff_text"] == ""
    assert empty_res["added_lines"] == 0
    assert empty_res["removed_lines"] == 0
    assert empty_res["similarity_pct"] == 100.0
    assert empty_res["truncated"] is False

    normal = compute_redline_diff("alpha\nbeta\ngamma", "alpha\nbeta 2\ngamma\ndelta")
    assert normal["added_lines"] == 2
    assert normal["removed_lines"] == 1
    assert normal["truncated"] is False
    assert isinstance(normal["similarity_pct"], float)

    # Input line cap before unified_diff (I19)
    many_lines_base = "\n".join(f"line-{i}" for i in range(MAX_DIFF_INPUT_LINES + 50))
    many_lines_prop = "\n".join(f"line-{i}" for i in range(MAX_DIFF_INPUT_LINES + 50))
    line_cap_res = compute_redline_diff(many_lines_base, many_lines_prop)
    assert line_cap_res["truncated"] is True

    # Output diff line cap
    huge_a = "\n".join(f"old-{i}" for i in range(MAX_DIFF_INPUT_LINES))
    huge_b = "\n".join(f"new-{i}" for i in range(MAX_DIFF_INPUT_LINES))
    out_cap_res = compute_redline_diff(huge_a, huge_b)
    assert out_cap_res["truncated"] is True
    assert len(out_cap_res["diff_text"].splitlines()) <= MAX_DIFF_LINES

    # Similarity char cap disables SequenceMatcher ratio
    long_base = "a" * (MAX_SIMILARITY_CHARS + 10)
    long_prop = "b" * (MAX_SIMILARITY_CHARS + 10)
    sim_cap_res = compute_redline_diff(long_base, long_prop)
    assert sim_cap_res["similarity_pct"] is None
    assert sim_cap_res["truncated"] is False

    # Input char cap sets truncated=True
    char_cap_res = compute_redline_diff("x" * (MAX_DIFF_CHARS + 5), "x")
    assert char_cap_res["truncated"] is True


def test_clm_render_safe_tokens_and_assemble_contract_text(tenant_a, admin_user, clm_clause, clm_approved_clause):
    # Zero SSTI: arithmetic expression stays unexecuted literal; unknown dotted token vanishes
    rendered = render_safe_tokens(
        "Expr={{ 7*7 }} Secret={{ config.SECRET_KEY }} Name={{ party }} None={{ empty }}",
        {"party": "<b>Acme</b>", "empty": None},
        escape_html=True,
    )
    assert "49" not in rendered
    assert "{{ 7*7 }}" in rendered
    assert "config.SECRET_KEY" not in rendered
    assert "&lt;b&gt;Acme&lt;/b&gt;" in rendered
    assert "None=" in rendered

    raw_rendered = render_safe_tokens("Party={{ party }}", {"party": "<Acme>"}, escape_html=False)
    assert raw_rendered == "Party=<Acme>"

    # Assemble with template + blank fallback tier -> listed in missing_clauses
    tmpl = DocumentTemplate.objects.create(
        tenant=tenant_a,
        name="Assembly Template",
        template_type="contract",
        category="legal",
        content="Agreement for {{ counterparty }}",
        owner=admin_user,
    )
    assembled = assemble_contract_text(
        tmpl,
        [
            {"clause": clm_clause, "tier": "fallback_tier_1"},  # blank on clm_clause
            {"clause": clm_approved_clause, "tier": "invalid_tier"},  # defaults to preferred
        ],
        tokens={"counterparty": "<b>Northwind</b>", "term_years": 5},
        escape_html=True,
    )
    assert "Agreement for &lt;b&gt;Northwind&lt;/b&gt;" in assembled["assembled_text"]
    assert clm_clause.code in assembled["missing_clauses"]
    assert clm_approved_clause.code not in assembled["missing_clauses"]
    assert len(assembled["selected_clauses_json"]) == 2
    assert assembled["selected_clauses_json"][1]["tier"] == "preferred"
    assert assembled["truncated"] is False

    # Truncation at MAX_ASSEMBLED_CHARS (I20)
    big_clause = _clm_make_clause(
        tenant_a,
        admin_user,
        code="BIG-ASM",
        preferred_text="Z" * (MAX_ASSEMBLED_CHARS + 500),
    )
    big_out = assemble_contract_text(None, [{"clause": big_clause, "tier": "preferred"}])
    assert big_out["truncated"] is True
    assert len(big_out["assembled_text"]) == MAX_ASSEMBLED_CHARS


def test_clm_recompute_contract_risk_and_save_skip(tenant_a, admin_user, clm_party, clm_contract):
    # Unsaved contract returns (0, "low")
    unsaved = ClmContract(tenant=tenant_a, title="Unsaved", counterparty=clm_party, owner=admin_user)
    assert recompute_contract_risk(unsaved) == (0, "low")
    assert unsaved.risk_score == 0
    assert unsaved.risk_tier == "low"

    # Excluded rounds: superseded and rejected must NOT add risk
    _clm_make_round(
        tenant_a, clm_contract, playbook_position_used="walk_away_breach", deviation_risk="critical", status="superseded"
    )
    _clm_make_round(
        tenant_a, clm_contract, playbook_position_used="walk_away_breach", deviation_risk="critical", status="rejected"
    )
    # Completed/waived/superseded obligations must NOT add risk
    _clm_make_obligation(tenant_a, clm_contract, status="completed", risk_level="critical")
    _clm_make_obligation(tenant_a, clm_contract, status="waived", risk_level="critical")
    _clm_make_obligation(tenant_a, clm_contract, status="superseded", risk_level="critical")

    # Unchanged score skips save() (I12)
    with patch.object(clm_contract, "save", wraps=clm_contract.save) as spy_save:
        score, tier = recompute_contract_risk(clm_contract, save=True)
    assert (score, tier) == (0, "low")
    spy_save.assert_not_called()

    # Exact scoring: custom_dev (15) + high_risk (10) = 25 (medium)
    _clm_make_round(
        tenant_a, clm_contract, playbook_position_used="custom_deviation", deviation_risk="high", status="open"
    )
    assert recompute_contract_risk(clm_contract, save=False) == (25, "medium")

    # Plus overdue pending obligation (10) + at_risk (12) = 47 (medium)
    today = timezone.localdate()
    _clm_make_obligation(tenant_a, clm_contract, status="pending", due_date=today - timedelta(days=2), risk_level="low")
    _clm_make_obligation(tenant_a, clm_contract, status="at_risk", due_date=today + timedelta(days=5), risk_level="low")
    assert recompute_contract_risk(clm_contract, save=True) == (47, "medium")
    clm_contract.refresh_from_db()
    assert clm_contract.risk_score == 47
    assert clm_contract.risk_tier == "medium"

    # Cap at 100 (critical) with breached + walk_away_breach + critical obligation
    _clm_make_round(
        tenant_a, clm_contract, playbook_position_used="walk_away_breach", deviation_risk="critical", status="open"
    )
    _clm_make_obligation(tenant_a, clm_contract, status="breached", risk_level="critical")
    assert recompute_contract_risk(clm_contract, save=True) == (100, "critical")

    assert risk_tier_from_score(0) == "low"
    assert risk_tier_from_score(24) == "low"
    assert risk_tier_from_score(25) == "medium"
    assert risk_tier_from_score(49) == "medium"
    assert risk_tier_from_score(50) == "high"
    assert risk_tier_from_score(74) == "high"
    assert risk_tier_from_score(75) == "critical"
    assert risk_tier_from_score(100) == "critical"


def test_clm_transition_contract_stage_and_milestones(clm_contract, admin_user):
    # Disallowed jump draft -> executed
    with pytest.raises(ValidationError):
        transition_contract_stage(clm_contract, "executed", actor=admin_user)

    # Allowed draft -> internal_review sets timestamp once
    transition_contract_stage(clm_contract, "internal_review", actor=admin_user)
    first_review_ts = clm_contract.submitted_for_review_at
    assert first_review_ts is not None
    assert clm_contract.lifecycle_stage == "internal_review"

    # Move to negotiation then back to internal_review -> timestamp preserved
    transition_contract_stage(clm_contract, "negotiation", actor=admin_user)
    assert clm_contract.negotiation_started_at is not None
    transition_contract_stage(clm_contract, "internal_review", actor=admin_user)
    assert clm_contract.submitted_for_review_at == first_review_ts

    # Terminate stores stripped reason and timestamp
    transition_contract_stage(
        clm_contract, "terminated", actor=admin_user, reason="  Mutual exit agreement  "
    )
    clm_contract.refresh_from_db()
    assert clm_contract.lifecycle_stage == "terminated"
    assert clm_contract.terminated_at is not None
    assert clm_contract.termination_reason == "Mutual exit agreement"


def test_clm_misc_helpers_and_deletion_block_reason(tenant_a, admin_user, clm_contract, clm_document, clm_document_version):
    today = timezone.localdate()
    assert compute_notice_deadline(None, 30) is None
    assert compute_notice_deadline(today, None) is None
    assert compute_notice_deadline(today, 30, term_type="evergreen") is None
    assert compute_notice_deadline(today, 99999, term_type="fixed") == today - timedelta(days=MAX_NOTICE_DAYS)
    assert compute_alert_trigger_date(None, 10) is None
    assert compute_alert_trigger_date(today, -5) == today
    now = timezone.now()
    assert compute_turnaround_hours(now, None) is None
    assert compute_turnaround_hours(now, now - timedelta(seconds=1)) is None

    # Deletion allowed on unlocked draft
    assert contract_deletion_block_reason(tenant_a, clm_contract) is None

    # Active legal hold blocks deletion
    hold = DocumentLegalHold.objects.create(
        tenant=tenant_a,
        document=clm_document,
        matter_name="Litigation Hold",
        hold_reason="regulatory_audit",
        placed_by=admin_user,
        is_active=True,
    )
    assert "legal hold" in contract_deletion_block_reason(tenant_a, clm_contract).lower()
    hold.is_active = False
    hold.save(update_fields=["is_active"])

    # Locked record declaration blocks deletion
    sched = RetentionSchedule.objects.create(
        tenant=tenant_a,
        name="CLM Test Retention",
        code="RET-CLM-TST",
        compliance_framework="irs_tax",
        retention_mode="regulatory_worm",
        retention_period_years=7,
        trigger_type="declaration_date",
        cutoff_rule="fiscal_year_end",
        disposition_action="destroy",
    )
    RecordDeclaration.objects.create(
        tenant=tenant_a,
        document=clm_document,
        version=clm_document_version,
        retention_schedule=sched,
        declared_by=admin_user,
        record_status="active",
        is_locked=True,
    )
    assert "record declaration" in contract_deletion_block_reason(tenant_a, clm_contract).lower()

    # Immutable stage blocks deletion even without holds
    clm_contract.document = None
    clm_contract.lifecycle_stage = "executed"
    assert "immutable stage" in contract_deletion_block_reason(tenant_a, clm_contract).lower()


def test_clm_validate_no_cycle_depth_limit(tenant_a, admin_user):
    parent = None
    nodes = []
    for idx in range(MAX_CYCLE_DEPTH + 1):
        node = ClmClause(
            tenant=tenant_a,
            code=f"DEP-{idx:03d}",
            title=f"Depth {idx}",
            preferred_text="Text.",
            parent_clause=parent,
            owner=admin_user,
        )
        node.save()
        nodes.append(node)
        parent = node

    too_deep = ClmClause(
        tenant=tenant_a,
        code="DEP-OVER",
        title="Too Deep",
        preferred_text="Text.",
        parent_clause=nodes[-1],
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc:
        validate_no_cycle(too_deep, "parent_clause", label="clause")
    assert "parent_clause" in exc.value.message_dict
