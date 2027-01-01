"""Unit and validation tests for Sub-module 13.16 Contract Lifecycle Management (CLM) forms."""

import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.forms.utils import ErrorList
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounting.models import Currency, PaymentTerm
from apps.accounts.models import Role
from apps.core.models import OrgUnit, Party
from apps.documents.forms import (
    ClmClauseForm,
    ClmContractAssembleForm,
    ClmContractEnvelopeForm,
    ClmContractForm,
    ClmContractStageForm,
    ClmNegotiationDecisionForm,
    ClmNegotiationRoundForm,
    ClmObligationForm,
    ClmObligationTransitionForm,
)
from apps.documents.models import (
    ClmClause,
    ClmContract,
    ClmNegotiationRound,
    ClmObligation,
    Document,
    DocumentApprovalWorkflow,
    DocumentDraft,
    DocumentExternalConnector,
    DocumentReviewComment,
    DocumentShare,
    DocumentTask,
    DocumentTemplate,
    DocumentVersion,
    ElectronicForm,
    ElectronicFormSubmission,
    TemplateSection,
)
from apps.documents.services.contract_lifecycle import (
    ALLOWED_ENVELOPE_TRANSITIONS,
    MAX_NOTICE_DAYS,
)
from apps.documents.tests.conftest import CLM_FORM_FIELDS

pytestmark = pytest.mark.django_db


def _clm_clause_payload(**overrides):
    data = {
        "code": "IND-001",
        "title": "Standard Indemnification",
        "category": "indemnification",
        "jurisdiction": "US-DE",
        "governing_law": "Delaware",
        "applicable_contract_types": json.dumps(["msa", "sow"]),
        "preferred_text": "Provider shall indemnify Client against third-party IP claims.",
        "fallback_tier_1_text": "",
        "fallback_tier_2_text": "",
        "walk_away_position": "",
        "guidance_notes": "",
        "risk_level": "medium",
        "deviation_triggers": json.dumps({}),
        "version": "1.0",
        "is_pre_approved": False,
        "is_mandatory": False,
        "effective_from": "",
        "parent_clause": "",
        "template_section": "",
        "escalation_role": "",
    }
    data.update(overrides)
    return data


def _clm_contract_payload(counterparty, **overrides):
    today = timezone.localdate()
    data = {
        "title": "Acme Cloud Services MSA",
        "contract_type": "msa",
        "direction": "buy_side",
        "execution_method": "native_dms",
        "external_envelope_id": "",
        "external_signing_url": "",
        "governing_law": "Delaware",
        "jurisdiction": "US-DE",
        "total_contract_value": "50000.00",
        "annual_contract_value": "50000.00",
        "effective_date": today.isoformat(),
        "expiration_date": (today + timedelta(days=365)).isoformat(),
        "term_type": "fixed",
        "auto_renew": False,
        "renewal_term_months": "",
        "renewal_notice_days": "30",
        "assembly_notes": "",
        "source_module": "none",
        "source_ref_number": "",
        "parent_contract": "",
        "document": "",
        "active_version": "",
        "template": "",
        "draft": "",
        "intake_submission": "",
        "approval_workflow": "",
        "esign_connector": "",
        "certificate_document": "",
        "counterparty": counterparty.pk,
        "org_unit": "",
        "legal_counsel": "",
        "currency": "",
        "payment_term": "",
    }
    data.update(overrides)
    return data


def _clm_round_payload(contract, **overrides):
    data = {
        "contract": contract.pk,
        "clause": "",
        "party_turn": "internal",
        "title": "Liability Cap Revision",
        "counterparty_party": "",
        "counterparty_contact_name": "Jordan Lee",
        "counterparty_contact_email": "jordan@partner.example",
        "playbook_position_used": "standard",
        "deviation_risk": "low",
        "baseline_text": "Liability capped at 12 months of fees.",
        "proposed_text": "Liability capped at 24 months of fees.",
        "change_rationale": "Commercial compromise.",
        "base_version": "",
        "revised_version": "",
        "share": "",
        "approval_workflow": "",
        "review_comment": "",
    }
    data.update(overrides)
    return data


def _clm_obligation_payload(contract, **overrides):
    due = timezone.localdate() + timedelta(days=30)
    data = {
        "contract": contract.pk,
        "clause": "",
        "title": "Quarterly SLA Report",
        "description": "Deliver uptime telemetry report.",
        "obligation_type": "sla_target",
        "responsible_party": "counterparty",
        "frequency": "quarterly",
        "due_date": due.isoformat(),
        "next_review_date": "",
        "notice_lead_days": "15",
        "sla_metric_target": "99.9%",
        "sla_actual_value": "",
        "financial_exposure": "2500.00",
        "currency": "",
        "risk_level": "medium",
        "owner": "",
        "owner_role": "",
        "org_unit": "",
        "evidence_document": "",
        "evidence_notes": "",
        "task": "",
        "notes": "",
    }
    data.update(overrides)
    return data


def _clm_make_clause(tenant, owner, code, **overrides):
    defaults = {
        "tenant": tenant,
        "code": code,
        "title": f"Clause {code}",
        "category": "other",
        "preferred_text": "Standard text.",
        "risk_level": "low",
        "status": "draft",
        "owner": owner,
    }
    defaults.update(overrides)
    obj = ClmClause(**defaults)
    obj.full_clean()
    obj.save()
    return obj


def _clm_make_contract(tenant, owner, counterparty, title="Contract", **overrides):
    defaults = {
        "tenant": tenant,
        "title": title,
        "contract_type": "msa",
        "direction": "buy_side",
        "counterparty": counterparty,
        "owner": owner,
    }
    defaults.update(overrides)
    obj = ClmContract(**defaults)
    obj.full_clean()
    obj.save()
    return obj


def _clm_make_doc(tenant, owner, title):
    return Document.objects.create(
        tenant=tenant,
        title=title,
        document_type="contract",
        classification="internal",
        status="draft",
        owner=owner,
    )


def _clm_make_version(tenant, owner, doc, label="1.0.0", major=1, minor=0, patch=0):
    return DocumentVersion.objects.create(
        tenant=tenant,
        document=doc,
        version_label=label,
        major_number=major,
        minor_number=minor,
        patch_number=patch,
        version_type="major",
        status="approved",
        is_official=True,
        extracted_text=f"Text for {doc.title} {label}",
        author=owner,
    )


def _clm_make_workflow(tenant, owner, doc, version, title="Workflow"):
    return DocumentApprovalWorkflow.objects.create(
        tenant=tenant,
        document=doc,
        version=version,
        title=title,
        workflow_type="sequential",
        status="pending",
        initiator=owner,
    )


def _clm_make_template(tenant, owner, name, is_active=True):
    return DocumentTemplate.objects.create(
        tenant=tenant,
        name=name,
        template_type="contract",
        category="legal",
        content="<p>Template body {{counterparty_name}}</p>",
        owner=owner,
        is_active=is_active,
    )


def _clm_make_section(tenant, template, title, order=1):
    return TemplateSection.objects.create(
        tenant=tenant,
        template=template,
        title=title,
        section_type="clause",
        content="Section text.",
        order=order,
    )


def _clm_make_role(tenant, name):
    obj, _ = Role.objects.get_or_create(tenant=tenant, name=name)
    return obj


def _clm_make_org_unit(tenant, name):
    return OrgUnit.objects.create(tenant=tenant, name=name, kind="department")


def _clm_make_inactive_currency():
    obj, _ = Currency.objects.get_or_create(
        code="ZZX",
        defaults={"name": "Inactive Legacy Currency", "symbol": "Z", "is_active": False},
    )
    if obj.is_active:
        obj.is_active = False
        obj.save(update_fields=["is_active"])
    return obj


def _clm_make_payment_term(tenant, name="Globex Net 45"):
    obj, _ = PaymentTerm.objects.get_or_create(
        tenant=tenant,
        name=name,
        defaults={"days_due": 45, "is_active": True},
    )
    return obj


def _clm_make_esign_connector(tenant, owner, name="Foreign eSign"):
    obj = DocumentExternalConnector(
        tenant=tenant,
        name=name,
        connector_family="esignature",
        provider="docusign",
        auth_mode="oauth2",
        sync_direction="bidirectional",
        status="connected",
        base_url="https://foreign-sign.example.com/api",
        conflict_policy="dms_wins",
        is_sandbox=True,
        owner=owner,
    )
    obj.full_clean()
    obj.save()
    return obj


def _clm_make_submission(tenant, owner, idx):
    ef = ElectronicForm.objects.create(
        tenant=tenant,
        title=f"CLM Intake Form {idx}",
        slug=f"clm-intake-form-{idx}",
        category="intake",
        status="published",
        version_number=1,
        published_at=timezone.now(),
        schema_json=[
            {"key": "vendor", "label": "Vendor", "type": "short_text", "page": 1, "order": 1, "required": True}
        ],
        allow_web_intake=True,
        owner=owner,
    )
    sub = ElectronicFormSubmission(
        tenant=tenant,
        form=ef,
        submission_channel="web",
        status="submitted",
        response_data_json={"vendor": f"Vendor {idx}"},
    )
    sub.save()
    return sub


def _clm_assert_reject_foreign_via_clean(form, field_name, foreign_obj):
    """Bypass queryset narrowing to prove reject_foreign() defense-in-depth in form.clean()."""
    form.fields[field_name].queryset = form.fields[field_name].queryset.model.objects.all()
    assert not form.is_valid()
    assert field_name in form.errors
    assert "another workspace" in " ".join(form.errors[field_name]).lower()


# ---------------------------------------------------------------------------
# 1. ClmClauseForm
# ---------------------------------------------------------------------------


def test_clm_clause_form_meta_fields_and_exclusions(tenant_a):
    form = ClmClauseForm(tenant=tenant_a)
    assert list(form.Meta.fields) == list(CLM_FORM_FIELDS["ClmClauseForm"])
    excluded = (
        "id",
        "tenant",
        "number",
        "owner",
        "approved_by",
        "status",
        "is_locked",
        "superseded_at",
        "usage_count",
        "created_at",
        "updated_at",
    )
    for field in excluded:
        assert field not in form.Meta.fields
        assert field not in form.fields


def test_clm_clause_form_valid_uppercases_code_and_defaults_json(tenant_a):
    form = ClmClauseForm(
        data=_clm_clause_payload(
            code="  msa.indem_01  ",
            applicable_contract_types="",
            deviation_triggers="",
        ),
        tenant=tenant_a,
    )
    assert form.is_valid(), form.errors
    assert form.cleaned_data["code"] == "MSA.INDEM_01"
    assert form.cleaned_data["applicable_contract_types"] == []
    assert form.cleaned_data["deviation_triggers"] == {}


@pytest.mark.parametrize("bad_code", ["", "   ", "-BAD", "BAD CODE", "BAD@CODE", "A" * 51])
def test_clm_clause_form_invalid_code_rejected(tenant_a, bad_code):
    form = ClmClauseForm(data=_clm_clause_payload(code=bad_code), tenant=tenant_a)
    assert not form.is_valid()
    assert "code" in form.errors


def test_clm_clause_form_code_uniqueness_per_tenant(tenant_a, tenant_b, admin_b, clm_clause):
    dup = ClmClauseForm(
        data=_clm_clause_payload(code=clm_clause.code.lower()),
        tenant=tenant_a,
    )
    assert not dup.is_valid()
    assert "code" in dup.errors

    # Editing the same clause keeps its own code valid.
    edit_self = ClmClauseForm(
        data=_clm_clause_payload(code=clm_clause.code, title="Updated Title"),
        instance=clm_clause,
        tenant=tenant_a,
    )
    assert edit_self.is_valid(), edit_self.errors

    # Same code in a different tenant is permitted.
    other_tenant = ClmClauseForm(
        data=_clm_clause_payload(code=clm_clause.code),
        tenant=tenant_b,
    )
    assert other_tenant.is_valid(), other_tenant.errors
    saved = other_tenant.save(commit=False)
    saved.tenant = tenant_b
    saved.owner = admin_b
    saved.save()
    assert saved.pk is not None


@pytest.mark.parametrize(
    "raw_types",
    [
        json.dumps([["msa"]]),
        json.dumps([{}]),
        json.dumps([["msa"], {"k": "v"}]),
        json.dumps({"not": "a list"}),
        json.dumps(["unknown_type"]),
        json.dumps([123]),
    ],
)
def test_clm_clause_form_unhashable_and_invalid_contract_types_rejected(tenant_a, raw_types):
    """Regression test for I14: unhashable JSON list items must return ValidationError, not TypeError."""
    form = ClmClauseForm(
        data=_clm_clause_payload(applicable_contract_types=raw_types),
        tenant=tenant_a,
    )
    assert not form.is_valid()
    assert "applicable_contract_types" in form.errors


@pytest.mark.parametrize(
    "bad_triggers",
    [
        json.dumps(["not", "a", "dict"]),
        json.dumps({"regex_pattern": ".*"}),
        json.dumps({"forbidden_terms": "unlimited"}),
        json.dumps({"forbidden_terms": [""]}),
        json.dumps({"forbidden_terms": ["x" * 201]}),
        json.dumps({"forbidden_terms": [f"t{i}" for i in range(51)]}),
        json.dumps({"required_jurisdictions": [123]}),
        json.dumps({"numeric_thresholds": "bad"}),
        json.dumps({"numeric_thresholds": [{"metric": "val", "operator": "eq", "value": 10}]}),
        json.dumps({"numeric_thresholds": [{"metric": "val", "operator": "gt", "value": "NaN"}]}),
        json.dumps({"numeric_thresholds": [{"metric": "val", "operator": "gt", "value": "Infinity"}]}),
        json.dumps({"numeric_thresholds": [{"metric": "", "operator": "gt", "value": 10}]}),
        json.dumps({"requires_escalation_on_deviation": "yes"}),
    ],
)
def test_clm_clause_form_invalid_deviation_triggers_rejected(tenant_a, bad_triggers):
    form = ClmClauseForm(
        data=_clm_clause_payload(deviation_triggers=bad_triggers),
        tenant=tenant_a,
    )
    assert not form.is_valid()
    assert "deviation_triggers" in form.errors


def test_clm_clause_form_valid_deviation_triggers_accepted(tenant_a):
    payload = {
        "forbidden_terms": ["unlimited liability"],
        "required_jurisdictions": ["US-DE"],
        "numeric_thresholds": [
            {"metric": "contract_value", "operator": "gte", "value": 100000, "label": "Cap review"}
        ],
        "requires_escalation_on_deviation": True,
    }
    form = ClmClauseForm(
        data=_clm_clause_payload(deviation_triggers=json.dumps(payload)),
        tenant=tenant_a,
    )
    assert form.is_valid(), form.errors
    assert form.cleaned_data["deviation_triggers"] == payload


def test_clm_clause_form_parent_self_and_cycle_rejected(tenant_a, admin_user):
    c1 = _clm_make_clause(tenant_a, admin_user, "CYC-01")
    c2 = _clm_make_clause(tenant_a, admin_user, "CYC-02", parent_clause=c1)
    c3 = _clm_make_clause(tenant_a, admin_user, "CYC-03", parent_clause=c2)

    # Self excluded from dropdown and rejected if forced.
    edit_c1 = ClmClauseForm(instance=c1, tenant=tenant_a)
    assert c1.pk not in edit_c1.fields["parent_clause"].queryset.values_list("pk", flat=True)
    self_form = ClmClauseForm(
        data=_clm_clause_payload(code=c1.code, parent_clause=c1.pk),
        instance=c1,
        tenant=tenant_a,
    )
    assert not self_form.is_valid()
    assert "parent_clause" in self_form.errors

    # 2-node cycle c1 -> c2 -> c1.
    cycle_2 = ClmClauseForm(
        data=_clm_clause_payload(code=c1.code, parent_clause=c2.pk),
        instance=c1,
        tenant=tenant_a,
    )
    assert not cycle_2.is_valid()
    assert "parent_clause" in cycle_2.errors
    assert "cycle" in " ".join(cycle_2.errors["parent_clause"]).lower()

    # 3-node cycle c1 -> c3 -> c2 -> c1.
    cycle_3 = ClmClauseForm(
        data=_clm_clause_payload(code=c1.code, parent_clause=c3.pk),
        instance=c1,
        tenant=tenant_a,
    )
    assert not cycle_3.is_valid()
    assert "parent_clause" in cycle_3.errors
    assert "cycle" in " ".join(cycle_3.errors["parent_clause"]).lower()


def test_clm_clause_form_cross_tenant_fks_rejected(
    tenant_a, tenant_b, admin_b, clm_globex_clause
):
    b_tpl = _clm_make_template(tenant_b, admin_b, "Globex Template")
    b_sec = _clm_make_section(tenant_b, b_tpl, "Globex Section")
    b_role = _clm_make_role(tenant_b, "Globex Legal Reviewer")

    for field_name, foreign_obj in (
        ("parent_clause", clm_globex_clause),
        ("template_section", b_sec),
        ("escalation_role", b_role),
    ):
        # Standard queryset-scoped validation rejects foreign PK.
        scoped_form = ClmClauseForm(
            data=_clm_clause_payload(code=f"XT-{field_name[:4].upper()}", **{field_name: foreign_obj.pk}),
            tenant=tenant_a,
        )
        assert not scoped_form.is_valid()
        assert field_name in scoped_form.errors

        # Defense-in-depth reject_foreign() rejects even when queryset is widened.
        widened_form = ClmClauseForm(
            data=_clm_clause_payload(code=f"XF-{field_name[:4].upper()}", **{field_name: foreign_obj.pk}),
            tenant=tenant_a,
        )
        _clm_assert_reject_foreign_via_clean(widened_form, field_name, foreign_obj)


def test_clm_clause_form_template_section_dropdown_no_n_plus_one(tenant_a, admin_user):
    t1 = _clm_make_template(tenant_a, admin_user, "Template One")
    _clm_make_section(tenant_a, t1, "Section 1")
    with CaptureQueriesContext(connection) as q_one:
        form_one = ClmClauseForm(tenant=tenant_a)
        html_one = str(form_one["template_section"])
    assert "Section 1" in html_one

    for idx in range(2, 7):
        tpl = _clm_make_template(tenant_a, admin_user, f"Template {idx}")
        _clm_make_section(tenant_a, tpl, f"Section {idx}", order=idx)

    with CaptureQueriesContext(connection) as q_many:
        form_many = ClmClauseForm(tenant=tenant_a)
        html_many = str(form_many["template_section"])
    assert "Section 6" in html_many
    assert len(q_many) == len(q_one)
    assert len(q_many) <= 5


# ---------------------------------------------------------------------------
# 2. ClmContractForm
# ---------------------------------------------------------------------------


def test_clm_contract_form_meta_fields_and_exclusions(tenant_a):
    form = ClmContractForm(tenant=tenant_a)
    assert list(form.Meta.fields) == list(CLM_FORM_FIELDS["ClmContractForm"])
    excluded = (
        "id",
        "tenant",
        "number",
        "owner",
        "lifecycle_stage",
        "external_envelope_status",
        "notice_deadline",
        "risk_score",
        "risk_tier",
        "selected_clauses_json",
        "termination_reason",
        "submitted_for_review_at",
        "negotiation_started_at",
        "approved_at",
        "sent_for_signature_at",
        "executed_at",
        "terminated_at",
        "created_at",
        "updated_at",
    )
    for field in excluded:
        assert field not in form.Meta.fields
        assert field not in form.fields
    assert "form-check" in form.fields["auto_renew"].widget.attrs.get("class", "")


def test_clm_contract_form_non_admin_omits_esign_connector(
    tenant_a, clm_party, clm_esign_connector
):
    admin_form = ClmContractForm(tenant=tenant_a, can_edit_esign_connector=True)
    assert "esign_connector" in admin_form.fields

    non_admin_form = ClmContractForm(
        data=_clm_contract_payload(clm_party, esign_connector=clm_esign_connector.pk),
        tenant=tenant_a,
        can_edit_esign_connector=False,
    )
    assert "esign_connector" not in non_admin_form.fields
    assert non_admin_form.is_valid(), non_admin_form.errors
    assert "esign_connector" not in non_admin_form.cleaned_data


def test_clm_contract_form_global_currency_active_and_inactive_on_edit(
    tenant_a, admin_user, clm_party, clm_currency_usd
):
    inactive = _clm_make_inactive_currency()

    create_active = ClmContractForm(
        data=_clm_contract_payload(clm_party, currency=clm_currency_usd.pk),
        tenant=tenant_a,
    )
    assert create_active.is_valid(), create_active.errors
    assert create_active.cleaned_data["currency"] == clm_currency_usd

    create_inactive = ClmContractForm(
        data=_clm_contract_payload(clm_party, currency=inactive.pk),
        tenant=tenant_a,
    )
    assert inactive.pk not in create_inactive.fields["currency"].queryset.values_list("pk", flat=True)
    assert not create_inactive.is_valid()
    assert "currency" in create_inactive.errors

    existing = _clm_make_contract(tenant_a, admin_user, clm_party, title="Legacy Currency MSA", currency=inactive)
    edit_form = ClmContractForm(
        data=_clm_contract_payload(clm_party, title="Legacy Currency MSA", currency=inactive.pk),
        instance=existing,
        tenant=tenant_a,
    )
    assert inactive.pk in edit_form.fields["currency"].queryset.values_list("pk", flat=True)
    assert edit_form.is_valid(), edit_form.errors
    assert edit_form.cleaned_data["currency"] == inactive


def test_clm_contract_form_cross_tenant_fks_rejected(
    tenant_a,
    tenant_b,
    admin_b,
    clm_party,
    clm_globex_party,
    clm_globex_contract,
):
    b_org = _clm_make_org_unit(tenant_b, "Globex Legal")
    b_doc = _clm_make_doc(tenant_b, admin_b, "Globex Contract Doc")
    b_ver = _clm_make_version(tenant_b, admin_b, b_doc)
    b_tpl = _clm_make_template(tenant_b, admin_b, "Globex Template")
    b_draft = DocumentDraft.objects.create(
        tenant=tenant_b, title="Globex Draft", document_type="contract", content="Draft", author=admin_b
    )
    b_sub = _clm_make_submission(tenant_b, admin_b, 991)
    b_wf = _clm_make_workflow(tenant_b, admin_b, b_doc, b_ver, title="Globex WF")
    b_conn = _clm_make_esign_connector(tenant_b, admin_b, "Globex DocuSign")
    b_term = _clm_make_payment_term(tenant_b, "Globex Net 45")

    foreign_cases = (
        ("parent_contract", clm_globex_contract),
        ("document", b_doc),
        ("active_version", b_ver),
        ("template", b_tpl),
        ("draft", b_draft),
        ("intake_submission", b_sub),
        ("approval_workflow", b_wf),
        ("esign_connector", b_conn),
        ("certificate_document", b_doc),
        ("counterparty", clm_globex_party),
        ("org_unit", b_org),
        ("legal_counsel", admin_b),
        ("payment_term", b_term),
    )
    for field_name, foreign_obj in foreign_cases:
        data = _clm_contract_payload(clm_party)
        data[field_name] = foreign_obj.pk
        scoped = ClmContractForm(data=data, tenant=tenant_a)
        assert not scoped.is_valid(), f"Expected {field_name} to reject cross-tenant object"
        assert field_name in scoped.errors

        widened = ClmContractForm(data=dict(data), tenant=tenant_a)
        _clm_assert_reject_foreign_via_clean(widened, field_name, foreign_obj)


def test_clm_contract_form_non_esignature_connector_rejected(tenant_a, clm_party, clm_other_connector):
    form = ClmContractForm(
        data=_clm_contract_payload(clm_party, esign_connector=clm_other_connector.pk),
        tenant=tenant_a,
    )
    assert clm_other_connector.pk not in form.fields["esign_connector"].queryset.values_list("pk", flat=True)
    assert not form.is_valid()
    assert "esign_connector" in form.errors

    # Even if queryset is widened, clean() must enforce connector_family == "esignature".
    widened = ClmContractForm(
        data=_clm_contract_payload(clm_party, esign_connector=clm_other_connector.pk),
        tenant=tenant_a,
    )
    widened.fields["esign_connector"].queryset = DocumentExternalConnector.objects.filter(tenant=tenant_a)
    assert not widened.is_valid()
    assert "esign_connector" in widened.errors
    assert "esignature" in " ".join(widened.errors["esign_connector"]).lower()


def test_clm_contract_form_date_order_validation(tenant_a, clm_party):
    today = timezone.localdate()
    bad = ClmContractForm(
        data=_clm_contract_payload(
            clm_party,
            effective_date=today.isoformat(),
            expiration_date=(today - timedelta(days=1)).isoformat(),
        ),
        tenant=tenant_a,
    )
    assert not bad.is_valid()
    assert "expiration_date" in bad.errors

    same_day = ClmContractForm(
        data=_clm_contract_payload(
            clm_party,
            effective_date=today.isoformat(),
            expiration_date=today.isoformat(),
        ),
        tenant=tenant_a,
    )
    assert same_day.is_valid(), same_day.errors


def test_clm_contract_form_version_and_workflow_document_match(
    tenant_a, admin_user, clm_party, clm_document, clm_document_version, approval_workflow
):
    other_doc = _clm_make_doc(tenant_a, admin_user, "Other Contract Doc")
    other_ver = _clm_make_version(tenant_a, admin_user, other_doc, label="2.0.0", major=2)
    other_wf = _clm_make_workflow(tenant_a, admin_user, other_doc, other_ver, title="Other WF")

    # Matching document + version + workflow is valid.
    matching_wf = _clm_make_workflow(tenant_a, admin_user, clm_document, clm_document_version, title="Matching WF")
    ok = ClmContractForm(
        data=_clm_contract_payload(
            clm_party,
            document=clm_document.pk,
            active_version=clm_document_version.pk,
            approval_workflow=matching_wf.pk,
        ),
        tenant=tenant_a,
    )
    assert ok.is_valid(), ok.errors

    # active_version without document rejected.
    ver_no_doc = ClmContractForm(
        data=_clm_contract_payload(clm_party, document="", active_version=clm_document_version.pk),
        tenant=tenant_a,
    )
    assert not ver_no_doc.is_valid()
    assert "active_version" in ver_no_doc.errors

    # active_version from another document rejected.
    ver_mismatch = ClmContractForm(
        data=_clm_contract_payload(clm_party, document=clm_document.pk, active_version=other_ver.pk),
        tenant=tenant_a,
    )
    assert not ver_mismatch.is_valid()
    assert "active_version" in ver_mismatch.errors

    # approval_workflow without document rejected (M5).
    wf_no_doc = ClmContractForm(
        data=_clm_contract_payload(clm_party, document="", approval_workflow=matching_wf.pk),
        tenant=tenant_a,
    )
    assert not wf_no_doc.is_valid()
    assert "approval_workflow" in wf_no_doc.errors

    # approval_workflow from another document rejected (M5).
    wf_mismatch = ClmContractForm(
        data=_clm_contract_payload(clm_party, document=clm_document.pk, approval_workflow=other_wf.pk),
        tenant=tenant_a,
    )
    assert not wf_mismatch.is_valid()
    assert "approval_workflow" in wf_mismatch.errors

    # Fixture approval_workflow belongs to fixture `document`, not `clm_document`.
    wf_fixture_mismatch = ClmContractForm(
        data=_clm_contract_payload(clm_party, document=clm_document.pk, approval_workflow=approval_workflow.pk),
        tenant=tenant_a,
    )
    assert not wf_fixture_mismatch.is_valid()
    assert "approval_workflow" in wf_fixture_mismatch.errors


def test_clm_contract_form_source_module_and_numeric_bounds(tenant_a, clm_party):
    # source_module="none" rejects non-blank source_ref_number.
    bad_ref = ClmContractForm(
        data=_clm_contract_payload(clm_party, source_module="none", source_ref_number="SC-00010"),
        tenant=tenant_a,
    )
    assert not bad_ref.is_valid()
    assert "source_ref_number" in bad_ref.errors

    ok_ref = ClmContractForm(
        data=_clm_contract_payload(clm_party, source_module="scm", source_ref_number="SC-00010"),
        tenant=tenant_a,
    )
    assert ok_ref.is_valid(), ok_ref.errors

    # renewal_notice_days > 36500 rejected (I15); boundary 36500 accepted.
    bad_notice = ClmContractForm(
        data=_clm_contract_payload(clm_party, renewal_notice_days=str(MAX_NOTICE_DAYS + 1)),
        tenant=tenant_a,
    )
    assert not bad_notice.is_valid()
    assert "renewal_notice_days" in bad_notice.errors

    ok_notice = ClmContractForm(
        data=_clm_contract_payload(clm_party, renewal_notice_days=str(MAX_NOTICE_DAYS)),
        tenant=tenant_a,
    )
    assert ok_notice.is_valid(), ok_notice.errors

    # renewal_term_months=0 rejected (M10); 1 accepted.
    bad_months = ClmContractForm(
        data=_clm_contract_payload(clm_party, renewal_term_months="0"),
        tenant=tenant_a,
    )
    assert not bad_months.is_valid()
    assert "renewal_term_months" in bad_months.errors

    ok_months = ClmContractForm(
        data=_clm_contract_payload(clm_party, renewal_term_months="1"),
        tenant=tenant_a,
    )
    assert ok_months.is_valid(), ok_months.errors

    # Negative / NaN / Infinity decimals rejected cleanly.
    for bad_val in ("-10.00", "NaN", "Infinity", "-Infinity"):
        form = ClmContractForm(
            data=_clm_contract_payload(clm_party, total_contract_value=bad_val),
            tenant=tenant_a,
        )
        assert not form.is_valid()
        assert "total_contract_value" in form.errors


@pytest.mark.parametrize(
    "bad_url",
    [
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "ftp://files.example.com/contract.pdf",
        "https://user:secret@sign.example.com/env/1",
        "https://user@sign.example.com/env/1",
        "https://sign.example.com/env\\bad",
        "https://sign.example.com/env\x001",
    ],
)
def test_clm_contract_form_unsafe_signing_url_rejected(tenant_a, clm_party, bad_url):
    """Regression test for M1: unsafe schemes, userinfo, control chars, and backslashes rejected."""
    form = ClmContractForm(
        data=_clm_contract_payload(clm_party, external_signing_url=bad_url),
        tenant=tenant_a,
    )
    assert not form.is_valid()
    assert "external_signing_url" in form.errors


def test_clm_contract_form_protocol_relative_url_normalized_by_urlfield(tenant_a, clm_party):
    """Document Django URLField behavior: '//evil.example.com/sign' is normalized to 'http://evil.example.com/sign'."""
    form = ClmContractForm(
        data=_clm_contract_payload(clm_party, external_signing_url="//evil.example.com/sign"),
        tenant=tenant_a,
    )
    assert form.is_valid(), form.errors
    assert form.cleaned_data["external_signing_url"].startswith("http://evil.example.com/sign")


def test_clm_contract_form_safe_signing_url_accepted(tenant_a, clm_party):
    form = ClmContractForm(
        data=_clm_contract_payload(clm_party, external_signing_url="https://sign.example.com/envelopes/abc-123"),
        tenant=tenant_a,
    )
    assert form.is_valid(), form.errors


def test_clm_contract_form_parent_contract_cycle_rejected(tenant_a, admin_user, clm_party):
    c1 = _clm_make_contract(tenant_a, admin_user, clm_party, title="Root")
    c2 = _clm_make_contract(tenant_a, admin_user, clm_party, title="Child", parent_contract=c1)
    c3 = _clm_make_contract(tenant_a, admin_user, clm_party, title="Grandchild", parent_contract=c2)

    edit_c1 = ClmContractForm(instance=c1, tenant=tenant_a)
    assert c1.pk not in edit_c1.fields["parent_contract"].queryset.values_list("pk", flat=True)

    self_form = ClmContractForm(
        data=_clm_contract_payload(clm_party, title="Root", parent_contract=c1.pk),
        instance=c1,
        tenant=tenant_a,
    )
    assert not self_form.is_valid()
    assert "parent_contract" in self_form.errors

    cycle_form = ClmContractForm(
        data=_clm_contract_payload(clm_party, title="Root", parent_contract=c3.pk),
        instance=c1,
        tenant=tenant_a,
    )
    assert not cycle_form.is_valid()
    assert "parent_contract" in cycle_form.errors
    assert "cycle" in " ".join(cycle_form.errors["parent_contract"]).lower()


def test_clm_contract_form_intake_submission_dropdown_no_n_plus_one(tenant_a, admin_user):
    _clm_make_submission(tenant_a, admin_user, 1)
    with CaptureQueriesContext(connection) as q_one:
        form_one = ClmContractForm(tenant=tenant_a)
        html_one = str(form_one["intake_submission"])
    assert "DFSB-" in html_one

    for idx in range(2, 7):
        _clm_make_submission(tenant_a, admin_user, idx)

    with CaptureQueriesContext(connection) as q_many:
        form_many = ClmContractForm(tenant=tenant_a)
        html_many = str(form_many["intake_submission"])
    assert html_many.count("option value=") >= 7
    assert len(q_many) == len(q_one)


# ---------------------------------------------------------------------------
# 3. ClmContractAssembleForm
# ---------------------------------------------------------------------------


def test_clm_assemble_form_requires_template_or_clause(
    tenant_a, document_template, clm_approved_clause, clm_clause
):
    empty = ClmContractAssembleForm(data={"clause_tier": "preferred", "output_target": "draft"}, tenant=tenant_a)
    assert not empty.is_valid()
    assert empty.non_field_errors()

    tpl_only = ClmContractAssembleForm(
        data={"template": document_template.pk, "clause_tier": "preferred", "output_target": "draft"},
        tenant=tenant_a,
    )
    assert tpl_only.is_valid(), tpl_only.errors

    clause_only = ClmContractAssembleForm(
        data={"clauses": [clm_approved_clause.pk], "clause_tier": "fallback_tier_1", "output_target": "snapshot_only"},
        tenant=tenant_a,
    )
    assert clause_only.is_valid(), clause_only.errors

    # Draft clauses are excluded from the assemble queryset.
    draft_clause = ClmContractAssembleForm(
        data={"clauses": [clm_clause.pk], "clause_tier": "preferred", "output_target": "draft"},
        tenant=tenant_a,
    )
    assert not draft_clause.is_valid()
    assert "clauses" in draft_clause.errors


def test_clm_assemble_form_rejects_cross_tenant_template_and_clauses(
    tenant_a, tenant_b, admin_b, clm_globex_clause
):
    b_tpl = _clm_make_template(tenant_b, admin_b, "Globex Assemble Template", is_active=True)

    scoped_tpl = ClmContractAssembleForm(
        data={"template": b_tpl.pk, "clause_tier": "preferred", "output_target": "draft"},
        tenant=tenant_a,
    )
    assert not scoped_tpl.is_valid()
    assert "template" in scoped_tpl.errors

    widened_tpl = ClmContractAssembleForm(
        data={"template": b_tpl.pk, "clause_tier": "preferred", "output_target": "draft"},
        tenant=tenant_a,
    )
    widened_tpl.fields["template"].queryset = DocumentTemplate.objects.all()
    assert not widened_tpl.is_valid()
    assert "template" in widened_tpl.errors
    assert "another workspace" in " ".join(widened_tpl.errors["template"]).lower()

    scoped_clause = ClmContractAssembleForm(
        data={"clauses": [clm_globex_clause.pk], "clause_tier": "preferred", "output_target": "draft"},
        tenant=tenant_a,
    )
    assert not scoped_clause.is_valid()
    assert "clauses" in scoped_clause.errors

    widened_clause = ClmContractAssembleForm(
        data={"clauses": [clm_globex_clause.pk], "clause_tier": "preferred", "output_target": "draft"},
        tenant=tenant_a,
    )
    widened_clause.fields["clauses"].queryset = ClmClause.objects.all()
    assert not widened_clause.is_valid()
    assert "clauses" in widened_clause.errors
    assert "another workspace" in " ".join(widened_clause.errors["clauses"]).lower()


def test_clm_assemble_form_tokens_json_bounds(tenant_a, clm_approved_clause):
    """Regression test for I20: strict bounds on raw length, key count, key/value lengths, and scalar types."""
    base = {"clauses": [clm_approved_clause.pk], "clause_tier": "preferred", "output_target": "draft"}

    # Blank -> empty dict.
    blank = ClmContractAssembleForm(data={**base, "tokens_json": "   "}, tenant=tenant_a)
    assert blank.is_valid(), blank.errors
    assert blank.cleaned_data["tokens_json"] == {}

    # Flat valid scalars: str, int, float, None.
    valid_tokens = {"name": "Acme", "years": 3, "rate": 1.5, "opt": None}
    ok = ClmContractAssembleForm(data={**base, "tokens_json": json.dumps(valid_tokens)}, tenant=tenant_a)
    assert ok.is_valid(), ok.errors
    assert ok.cleaned_data["tokens_json"] == valid_tokens

    # Boundary: exactly 100 keys, 64-char key, 2000-char value pass.
    boundary_100 = {f"k{i}": "v" for i in range(100)}
    ok_100 = ClmContractAssembleForm(data={**base, "tokens_json": json.dumps(boundary_100)}, tenant=tenant_a)
    assert ok_100.is_valid(), ok_100.errors

    ok_key_val = ClmContractAssembleForm(
        data={**base, "tokens_json": json.dumps({"a" * 64: "x" * 2_000})}, tenant=tenant_a
    )
    assert ok_key_val.is_valid(), ok_key_val.errors

    # Raw JSON exactly 32,768 chars passes; 32,769 chars rejected (pad inside JSON so CharField.strip() keeps length).
    exact_payload = {f"k{i:02d}": "x" * 1_900 for i in range(17)}
    base_raw = json.dumps(exact_payload)
    assert len(base_raw) < 32_768
    exact_raw = base_raw[:-1] + " " * (32_768 - len(base_raw)) + "}"
    assert len(exact_raw) == 32_768
    ok_raw_limit = ClmContractAssembleForm(data={**base, "tokens_json": exact_raw}, tenant=tenant_a)
    assert ok_raw_limit.is_valid(), ok_raw_limit.errors

    over_raw_limit = base_raw[:-1] + " " * (32_769 - len(base_raw)) + "}"
    assert len(over_raw_limit) == 32_769

    bad_cases = (
        "{not json",
        json.dumps(["list", "not", "dict"]),
        json.dumps("string"),
        json.dumps(42),
        over_raw_limit,  # 32,769 chars
        json.dumps({f"k{i}": "v" for i in range(101)}),  # 101 keys
        json.dumps({"k" * 65: "v"}),  # key > 64 chars
        json.dumps({"k": "v" * 2_001}),  # value > 2,000 chars
        json.dumps({"flag": True}),  # bool rejected
        json.dumps({"flag": False}),  # bool rejected
        json.dumps({"nested": {"a": 1}}),  # nested dict rejected
        json.dumps({"arr": ["a"]}),  # nested list rejected
    )
    for bad_raw in bad_cases:
        form = ClmContractAssembleForm(data={**base, "tokens_json": bad_raw}, tenant=tenant_a)
        assert not form.is_valid(), f"Expected rejection for tokens_json len={len(bad_raw)} sample={bad_raw[:40]!r}"
        assert "tokens_json" in form.errors


def test_clm_assemble_form_lightweight_only_querysets(tenant_a):
    form = ClmContractAssembleForm(tenant=tenant_a)
    tpl_fields, tpl_defer = form.fields["template"].queryset.query.deferred_loading
    assert tpl_defer is False
    assert set(tpl_fields) == {"id", "number", "name", "version", "tenant_id"}
    assert "content" not in tpl_fields

    clause_fields, clause_defer = form.fields["clauses"].queryset.query.deferred_loading
    assert clause_defer is False
    assert set(clause_fields) == {"id", "number", "code", "title", "tenant_id"}
    assert "preferred_text" not in clause_fields
    assert "fallback_tier_1_text" not in clause_fields


# ---------------------------------------------------------------------------
# 4. ClmContractStageForm & ClmContractEnvelopeForm
# ---------------------------------------------------------------------------


def test_clm_stage_form_valid_and_invalid_choices(tenant_a):
    for stage_val, _ in ClmContract.LIFECYCLE_STAGE_CHOICES:
        form = ClmContractStageForm(data={"target_stage": stage_val, "termination_reason": "Valid reason."})
        assert form.is_valid(), form.errors

    bad_stage = ClmContractStageForm(data={"target_stage": "nonexistent_stage"})
    assert not bad_stage.is_valid()
    assert "target_stage" in bad_stage.errors

    too_long = ClmContractStageForm(data={"target_stage": "terminated", "termination_reason": "x" * 2_001})
    assert not too_long.is_valid()
    assert "termination_reason" in too_long.errors


def test_clm_envelope_form_meta_fields_and_transitions(tenant_a, clm_contract):
    form = ClmContractEnvelopeForm(instance=clm_contract, tenant=tenant_a)
    assert list(form.Meta.fields) == list(CLM_FORM_FIELDS["ClmContractEnvelopeForm"])
    for excluded in ("tenant", "owner", "lifecycle_stage", "risk_score", "notice_deadline"):
        assert excluded not in form.fields

    # Valid transitions for every source status.
    for old_status, allowed_targets in ALLOWED_ENVELOPE_TRANSITIONS.items():
        clm_contract.external_envelope_status = old_status
        clm_contract.save(update_fields=["external_envelope_status"])

        # Same-status save is always allowed.
        same = ClmContractEnvelopeForm(
            data={"execution_method": "docusign", "external_envelope_status": old_status},
            instance=clm_contract,
            tenant=tenant_a,
        )
        assert same.is_valid(), same.errors

        all_statuses = [c[0] for c in ClmContract.ENVELOPE_STATUS_CHOICES]
        for candidate in all_statuses:
            if candidate == old_status:
                continue
            clm_contract.refresh_from_db()
            cand_form = ClmContractEnvelopeForm(
                data={"execution_method": "docusign", "external_envelope_status": candidate},
                instance=clm_contract,
                tenant=tenant_a,
            )
            if candidate in allowed_targets:
                assert cand_form.is_valid(), f"{old_status}->{candidate}: {cand_form.errors}"
            else:
                assert not cand_form.is_valid(), f"Expected {old_status}->{candidate} to be rejected"
                assert "external_envelope_status" in cand_form.errors


def test_clm_envelope_form_positional_instance_argument(tenant_a, clm_contract):
    """Regression test for M9: positional `instance` must seed `_original_envelope_status` safely."""
    clm_contract.external_envelope_status = "completed"
    clm_contract.save(update_fields=["external_envelope_status"])

    # Pass `instance` as the 9th positional arg (BaseModelForm signature) with no kwarg.
    pos_get = ClmContractEnvelopeForm(
        None,
        None,
        "id_%s",
        None,
        None,
        ErrorList,
        ":",
        False,
        clm_contract,
        tenant=tenant_a,
    )
    assert pos_get._original_envelope_status == "completed"

    pos_post = ClmContractEnvelopeForm(
        {"execution_method": "docusign", "external_envelope_status": "sent"},
        None,
        "id_%s",
        None,
        None,
        ErrorList,
        ":",
        False,
        clm_contract,
        tenant=tenant_a,
    )
    assert not pos_post.is_valid()
    assert "external_envelope_status" in pos_post.errors

    # Unsaved instance safely defaults original status to "not_sent".
    unsaved_form = ClmContractEnvelopeForm(tenant=tenant_a)
    assert unsaved_form._original_envelope_status == "not_sent"


def test_clm_envelope_form_non_admin_connector_and_security_checks(
    tenant_a,
    tenant_b,
    admin_b,
    clm_contract,
    clm_esign_connector,
    clm_other_connector,
):
    non_admin = ClmContractEnvelopeForm(
        data={
            "execution_method": "docusign",
            "esign_connector": clm_esign_connector.pk,
            "external_envelope_status": "draft",
        },
        instance=clm_contract,
        tenant=tenant_a,
        can_edit_esign_connector=False,
    )
    assert "esign_connector" not in non_admin.fields
    assert non_admin.is_valid(), non_admin.errors

    # Non-eSignature connector rejected.
    wrong_family = ClmContractEnvelopeForm(
        data={
            "execution_method": "docusign",
            "esign_connector": clm_other_connector.pk,
            "external_envelope_status": "draft",
        },
        instance=clm_contract,
        tenant=tenant_a,
    )
    assert not wrong_family.is_valid()
    assert "esign_connector" in wrong_family.errors

    wrong_family_wide = ClmContractEnvelopeForm(
        data={
            "execution_method": "docusign",
            "esign_connector": clm_other_connector.pk,
            "external_envelope_status": "draft",
        },
        instance=clm_contract,
        tenant=tenant_a,
    )
    wrong_family_wide.fields["esign_connector"].queryset = DocumentExternalConnector.objects.filter(tenant=tenant_a)
    assert not wrong_family_wide.is_valid()
    assert "esign_connector" in wrong_family_wide.errors

    # Cross-tenant certificate_document and esign_connector rejected.
    b_doc = _clm_make_doc(tenant_b, admin_b, "Globex Cert")
    b_conn = _clm_make_esign_connector(tenant_b, admin_b, "Globex eSign Cert")
    for field_name, foreign_obj in (("certificate_document", b_doc), ("esign_connector", b_conn)):
        scoped = ClmContractEnvelopeForm(
            data={
                "execution_method": "docusign",
                "external_envelope_status": "draft",
                field_name: foreign_obj.pk,
            },
            instance=clm_contract,
            tenant=tenant_a,
        )
        assert not scoped.is_valid()
        assert field_name in scoped.errors

        widened = ClmContractEnvelopeForm(
            data={
                "execution_method": "docusign",
                "external_envelope_status": "draft",
                field_name: foreign_obj.pk,
            },
            instance=clm_contract,
            tenant=tenant_a,
        )
        _clm_assert_reject_foreign_via_clean(widened, field_name, foreign_obj)

    # Unsafe URL rejected; https URL accepted.
    bad_url = ClmContractEnvelopeForm(
        data={
            "execution_method": "docusign",
            "external_envelope_status": "draft",
            "external_signing_url": "javascript:alert(1)",
        },
        instance=clm_contract,
        tenant=tenant_a,
    )
    assert not bad_url.is_valid()
    assert "external_signing_url" in bad_url.errors

    good_url = ClmContractEnvelopeForm(
        data={
            "execution_method": "docusign",
            "external_envelope_status": "draft",
            "external_signing_url": "https://docusign.example.com/sign/env-1",
        },
        instance=clm_contract,
        tenant=tenant_a,
    )
    assert good_url.is_valid(), good_url.errors


# ---------------------------------------------------------------------------
# 5. ClmNegotiationRoundForm & ClmNegotiationDecisionForm
# ---------------------------------------------------------------------------


def test_clm_round_form_meta_fields_and_exclusions(tenant_a):
    form = ClmNegotiationRoundForm(tenant=tenant_a)
    assert list(form.Meta.fields) == list(CLM_FORM_FIELDS["ClmNegotiationRoundForm"])
    excluded = (
        "id",
        "tenant",
        "number",
        "round_number",
        "status",
        "diff_summary",
        "opened_at",
        "responded_at",
        "turnaround_hours",
        "decision_notes",
        "submitted_by",
        "decided_by",
        "created_at",
        "updated_at",
    )
    for field in excluded:
        assert field not in form.Meta.fields
        assert field not in form.fields


def test_clm_round_form_valid_minimal_create(tenant_a, clm_contract):
    form = ClmNegotiationRoundForm(data=_clm_round_payload(clm_contract), tenant=tenant_a)
    assert form.is_valid(), form.errors


def test_clm_round_form_cross_tenant_fks_rejected(
    tenant_a,
    tenant_b,
    admin_b,
    clm_contract,
    clm_globex_contract,
    clm_globex_clause,
    clm_globex_party,
):
    b_doc = _clm_make_doc(tenant_b, admin_b, "Globex Round Doc")
    b_ver = _clm_make_version(tenant_b, admin_b, b_doc)
    b_wf = _clm_make_workflow(tenant_b, admin_b, b_doc, b_ver, title="Globex Round WF")
    b_share = DocumentShare.objects.create(
        tenant=tenant_b,
        document=b_doc,
        version=b_ver,
        share_type="public_link",
        access_level="view",
        shared_by=admin_b,
    )
    b_comment = DocumentReviewComment.objects.create(
        tenant=tenant_b,
        document=b_doc,
        version=b_ver,
        workflow=b_wf,
        author=admin_b,
        annotation_type="note",
        content="Globex note",
        status="open",
    )

    foreign_cases = (
        ("contract", clm_globex_contract),
        ("clause", clm_globex_clause),
        ("counterparty_party", clm_globex_party),
        ("base_version", b_ver),
        ("revised_version", b_ver),
        ("share", b_share),
        ("approval_workflow", b_wf),
        ("review_comment", b_comment),
    )
    for field_name, foreign_obj in foreign_cases:
        data = _clm_round_payload(clm_contract)
        data[field_name] = foreign_obj.pk
        scoped = ClmNegotiationRoundForm(data=data, tenant=tenant_a)
        assert not scoped.is_valid(), f"Expected {field_name} to reject cross-tenant object"
        assert field_name in scoped.errors

        widened = ClmNegotiationRoundForm(data=dict(data), tenant=tenant_a)
        _clm_assert_reject_foreign_via_clean(widened, field_name, foreign_obj)


def test_clm_round_form_cross_document_linkage_rejected(
    tenant_a, admin_user, member_user, clm_party, clm_document, clm_document_version
):
    """Regression test for I16: reject DMS artifacts when contract.document is None or mismatched."""
    wf_a = _clm_make_workflow(tenant_a, admin_user, clm_document, clm_document_version, title="WF A")
    share_a = DocumentShare.objects.create(
        tenant=tenant_a,
        document=clm_document,
        version=clm_document_version,
        share_type="internal_user",
        access_level="view",
        shared_by=admin_user,
        shared_with_user=member_user,
    )
    comment_a = DocumentReviewComment.objects.create(
        tenant=tenant_a,
        document=clm_document,
        version=clm_document_version,
        workflow=wf_a,
        author=member_user,
        annotation_type="critique",
        content="Review comment A",
        status="open",
    )

    doc_b = _clm_make_doc(tenant_a, admin_user, "Unrelated Contract Doc B")
    ver_b = _clm_make_version(tenant_a, admin_user, doc_b, label="1.0.0", major=1)

    contract_no_doc = _clm_make_contract(tenant_a, admin_user, clm_party, title="No Doc Contract")
    contract_with_doc = _clm_make_contract(
        tenant_a, admin_user, clm_party, title="Linked Doc Contract", document=clm_document
    )

    # All 5 doc-linked FKs rejected when contract.document is None.
    for fk_name, fk_obj in (
        ("base_version", clm_document_version),
        ("revised_version", clm_document_version),
        ("share", share_a),
        ("approval_workflow", wf_a),
        ("review_comment", comment_a),
    ):
        form = ClmNegotiationRoundForm(
            data=_clm_round_payload(contract_no_doc, **{fk_name: fk_obj.pk}),
            tenant=tenant_a,
        )
        assert not form.is_valid()
        assert fk_name in form.errors
        assert "link a dms document" in " ".join(form.errors[fk_name]).lower()

    # Mismatched document rejected when contract.document is set to doc_b.
    contract_doc_b = _clm_make_contract(
        tenant_a, admin_user, clm_party, title="Doc B Contract", document=doc_b
    )
    for fk_name, fk_obj in (
        ("base_version", clm_document_version),
        ("revised_version", clm_document_version),
        ("share", share_a),
        ("approval_workflow", wf_a),
        ("review_comment", comment_a),
    ):
        form = ClmNegotiationRoundForm(
            data=_clm_round_payload(contract_doc_b, **{fk_name: fk_obj.pk}),
            tenant=tenant_a,
        )
        assert not form.is_valid()
        assert fk_name in form.errors
        assert "contract's dms document" in " ".join(form.errors[fk_name]).lower()

    # base_version.document_id != revised_version.document_id rejected (I16).
    mismatch_pair = ClmNegotiationRoundForm(
        data=_clm_round_payload(
            contract_with_doc,
            base_version=clm_document_version.pk,
            revised_version=ver_b.pk,
        ),
        tenant=tenant_a,
    )
    assert not mismatch_pair.is_valid()
    assert "revised_version" in mismatch_pair.errors
    assert "contract's dms document" in " ".join(mismatch_pair.errors["revised_version"]).lower()

    # Cross-document pair check also triggers directly when contract is absent.
    no_contract_data = _clm_round_payload(
        contract_with_doc,
        base_version=clm_document_version.pk,
        revised_version=ver_b.pk,
    )
    no_contract_data["contract"] = ""
    pair_no_contract = ClmNegotiationRoundForm(data=no_contract_data, tenant=tenant_a)
    assert not pair_no_contract.is_valid()
    assert "revised_version" in pair_no_contract.errors
    assert "same document" in " ".join(pair_no_contract.errors["revised_version"]).lower()

    # Matching versions/artifacts on the same document succeed.
    ver_a2 = _clm_make_version(tenant_a, admin_user, clm_document, label="1.1.0", major=1, minor=1)
    ok = ClmNegotiationRoundForm(
        data=_clm_round_payload(
            contract_with_doc,
            base_version=clm_document_version.pk,
            revised_version=ver_a2.pk,
            share=share_a.pk,
            approval_workflow=wf_a.pk,
            review_comment=comment_a.pk,
        ),
        tenant=tenant_a,
    )
    assert ok.is_valid(), ok.errors


def test_clm_round_form_share_and_review_comment_dropdowns_no_n_plus_one(
    tenant_a, admin_user, member_user
):
    doc1 = _clm_make_doc(tenant_a, admin_user, "Share Doc 1")
    ver1 = _clm_make_version(tenant_a, admin_user, doc1)
    DocumentShare.objects.create(
        tenant=tenant_a, document=doc1, version=ver1, share_type="internal_user",
        access_level="view", shared_by=admin_user, shared_with_user=member_user,
    )
    DocumentReviewComment.objects.create(
        tenant=tenant_a, document=doc1, version=ver1, author=admin_user,
        annotation_type="note", content="Note 1", status="open",
    )

    with CaptureQueriesContext(connection) as q_one:
        form_one = ClmNegotiationRoundForm(tenant=tenant_a)
        _ = str(form_one["share"]) + str(form_one["review_comment"]) + str(form_one["base_version"])

    for idx in range(2, 7):
        doc_i = _clm_make_doc(tenant_a, admin_user, f"Share Doc {idx}")
        ver_i = _clm_make_version(tenant_a, admin_user, doc_i)
        DocumentShare.objects.create(
            tenant=tenant_a, document=doc_i, version=ver_i, share_type="internal_user",
            access_level="view", shared_by=admin_user, shared_with_user=member_user,
        )
        DocumentReviewComment.objects.create(
            tenant=tenant_a, document=doc_i, version=ver_i, author=member_user,
            annotation_type="critique", content=f"Note {idx}", status="open",
        )

    with CaptureQueriesContext(connection) as q_many:
        form_many = ClmNegotiationRoundForm(tenant=tenant_a)
        html_many = str(form_many["share"]) + str(form_many["review_comment"]) + str(form_many["base_version"])
    assert "Share Doc 6" in html_many
    assert len(q_many) == len(q_one)


def test_clm_decision_form_valid_and_invalid(tenant_a):
    for status_val, _ in ClmNegotiationRound.STATUS_CHOICES:
        form = ClmNegotiationDecisionForm(data={"target_status": status_val, "decision_notes": "Approved."})
        assert form.is_valid(), form.errors

    bad_status = ClmNegotiationDecisionForm(data={"target_status": "bogus"})
    assert not bad_status.is_valid()
    assert "target_status" in bad_status.errors

    too_long = ClmNegotiationDecisionForm(data={"target_status": "accepted", "decision_notes": "x" * 2_001})
    assert not too_long.is_valid()
    assert "decision_notes" in too_long.errors


# ---------------------------------------------------------------------------
# 6. ClmObligationForm & ClmObligationTransitionForm
# ---------------------------------------------------------------------------


def test_clm_obligation_form_meta_fields_and_exclusions(tenant_a):
    form = ClmObligationForm(tenant=tenant_a)
    assert list(form.Meta.fields) == list(CLM_FORM_FIELDS["ClmObligationForm"])
    excluded = (
        "id",
        "tenant",
        "number",
        "status",
        "alert_trigger_date",
        "completed_at",
        "completed_by",
        "recurrence_count",
        "created_at",
        "updated_at",
    )
    for field in excluded:
        assert field not in form.Meta.fields
        assert field not in form.fields


def test_clm_obligation_form_global_currency_active_and_inactive_on_edit(
    tenant_a, clm_contract, clm_currency_usd
):
    inactive = _clm_make_inactive_currency()

    ok_create = ClmObligationForm(
        data=_clm_obligation_payload(clm_contract, currency=clm_currency_usd.pk),
        tenant=tenant_a,
    )
    assert ok_create.is_valid(), ok_create.errors
    assert ok_create.cleaned_data["currency"] == clm_currency_usd

    bad_create = ClmObligationForm(
        data=_clm_obligation_payload(clm_contract, currency=inactive.pk),
        tenant=tenant_a,
    )
    assert inactive.pk not in bad_create.fields["currency"].queryset.values_list("pk", flat=True)
    assert not bad_create.is_valid()
    assert "currency" in bad_create.errors

    obl = ClmObligation(
        tenant=tenant_a,
        contract=clm_contract,
        title="Legacy Currency Fee",
        currency=inactive,
    )
    obl.full_clean()
    obl.save()

    edit_form = ClmObligationForm(
        data=_clm_obligation_payload(clm_contract, title="Legacy Currency Fee", currency=inactive.pk),
        instance=obl,
        tenant=tenant_a,
    )
    assert inactive.pk in edit_form.fields["currency"].queryset.values_list("pk", flat=True)
    assert edit_form.is_valid(), edit_form.errors
    assert edit_form.cleaned_data["currency"] == inactive


def test_clm_obligation_form_cross_tenant_fks_rejected(
    tenant_a, tenant_b, admin_b, clm_contract, clm_globex_contract, clm_globex_clause
):
    b_role = _clm_make_role(tenant_b, "Globex Obligation Owner")
    b_org = _clm_make_org_unit(tenant_b, "Globex Compliance")
    b_doc = _clm_make_doc(tenant_b, admin_b, "Globex Evidence Doc")
    b_task = DocumentTask.objects.create(
        tenant=tenant_b,
        document=b_doc,
        title="Globex Task",
        task_type="review",
        priority="medium",
        status="pending",
        assigned_by=admin_b,
        assigned_to=admin_b,
    )

    foreign_cases = (
        ("contract", clm_globex_contract),
        ("clause", clm_globex_clause),
        ("owner", admin_b),
        ("owner_role", b_role),
        ("org_unit", b_org),
        ("evidence_document", b_doc),
        ("task", b_task),
    )
    for field_name, foreign_obj in foreign_cases:
        data = _clm_obligation_payload(clm_contract)
        data[field_name] = foreign_obj.pk
        scoped = ClmObligationForm(data=data, tenant=tenant_a)
        assert not scoped.is_valid(), f"Expected {field_name} to reject cross-tenant object"
        assert field_name in scoped.errors

        widened = ClmObligationForm(data=dict(data), tenant=tenant_a)
        _clm_assert_reject_foreign_via_clean(widened, field_name, foreign_obj)


def test_clm_obligation_form_notice_lead_days_and_exposure_bounds(tenant_a, clm_contract):
    """Regression test for I15: notice_lead_days > 36500 and negative/non-finite exposure rejected."""
    bad_lead = ClmObligationForm(
        data=_clm_obligation_payload(clm_contract, notice_lead_days=str(MAX_NOTICE_DAYS + 1)),
        tenant=tenant_a,
    )
    assert not bad_lead.is_valid()
    assert "notice_lead_days" in bad_lead.errors

    neg_lead = ClmObligationForm(
        data=_clm_obligation_payload(clm_contract, notice_lead_days="-1"),
        tenant=tenant_a,
    )
    assert not neg_lead.is_valid()
    assert "notice_lead_days" in neg_lead.errors

    ok_lead = ClmObligationForm(
        data=_clm_obligation_payload(clm_contract, notice_lead_days=str(MAX_NOTICE_DAYS)),
        tenant=tenant_a,
    )
    assert ok_lead.is_valid(), ok_lead.errors

    for bad_exp in ("-1.00", "NaN", "Infinity", "-Infinity"):
        form = ClmObligationForm(
            data=_clm_obligation_payload(clm_contract, financial_exposure=bad_exp),
            tenant=tenant_a,
        )
        assert not form.is_valid()
        assert "financial_exposure" in form.errors


def test_clm_obligation_form_task_dropdown_no_n_plus_one(tenant_a, admin_user, member_user):
    doc1 = _clm_make_doc(tenant_a, admin_user, "Task Doc 1")
    DocumentTask.objects.create(
        tenant=tenant_a, document=doc1, title="Task 1", task_type="review",
        priority="low", status="pending", assigned_by=admin_user, assigned_to=member_user,
    )

    with CaptureQueriesContext(connection) as q_one:
        form_one = ClmObligationForm(tenant=tenant_a)
        _ = str(form_one["task"])

    for idx in range(2, 7):
        doc_i = _clm_make_doc(tenant_a, admin_user, f"Task Doc {idx}")
        DocumentTask.objects.create(
            tenant=tenant_a, document=doc_i, title=f"Task {idx}", task_type="review",
            priority="medium", status="pending", assigned_by=admin_user, assigned_to=member_user,
        )

    with CaptureQueriesContext(connection) as q_many:
        form_many = ClmObligationForm(tenant=tenant_a)
        html_many = str(form_many["task"])
    assert "Task 6" in html_many
    assert len(q_many) == len(q_one)


def test_clm_obligation_transition_form_valid_and_invalid(tenant_a):
    for status_val, _ in ClmObligation.STATUS_CHOICES:
        form = ClmObligationTransitionForm(data={"target_status": status_val, "evidence_notes": "Evidence attached."})
        assert form.is_valid(), form.errors

    bad_status = ClmObligationTransitionForm(data={"target_status": "invalid_state"})
    assert not bad_status.is_valid()
    assert "target_status" in bad_status.errors

    too_long = ClmObligationTransitionForm(data={"target_status": "completed", "evidence_notes": "x" * 2_001})
    assert not too_long.is_valid()
    assert "evidence_notes" in too_long.errors
