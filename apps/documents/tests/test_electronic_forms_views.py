"""View & integration tests for Sub-module 13.15 Electronic Forms & Data Capture."""

import csv
import io
import json
import re
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.core.models.Notification import NotificationChannel, NotificationRule
from apps.core.models.OrgUnit import OrgUnit
from apps.core.navigation import LIVE_LINKS
from apps.documents.models.AuditReporting.DocumentAuditTrails import DocumentAuditTrail
from apps.documents.models.DocumentAuthoring.DocumentDrafts import DocumentDraft
from apps.documents.models.DocumentAuthoring.DocumentTemplates import DocumentTemplate
from apps.documents.models.ElectronicForms.ElectronicForms import ElectronicForm
from apps.documents.models.ElectronicForms.ElectronicFormSubmissions import (
    ElectronicFormSubmission,
)
from apps.documents.models.ElectronicForms.FormDocumentRules import FormDocumentRule
from apps.documents.models.ElectronicForms.FormWorkflowSteps import FormWorkflowStep
from apps.documents.models.RecordsManagement.RecordDeclarations import RecordDeclaration
from apps.documents.models.RecordsManagement.RetentionSchedules import RetentionSchedule
from apps.documents.models.VersionControl.Documents import Document
from apps.documents.models.VersionControl.DocumentVersions import DocumentVersion
from apps.documents.tests.conftest import (
    ELECTRONIC_FORMS_PASSCODE,
    ELECTRONIC_FORMS_URL_NAMES,
    _electronic_forms_build_submission,
)

pytestmark = pytest.mark.django_db
User = get_user_model()


# ---------------------------------------------------------------------------
# Module-level helpers (all prefixed _electronic_forms_*)
# ---------------------------------------------------------------------------

def _electronic_forms_client(user=None):
    client = Client()
    if user is not None:
        client.force_login(user)
    return client


def _electronic_forms_make_member(tenant, suffix="member"):
    user = User.objects.create_user(
        username=f"ef_{suffix}",
        email=f"ef_{suffix}@acme.example",
        password="TestPassword123!",
        tenant=tenant,
        is_tenant_admin=False,
        is_staff=False,
        is_superuser=False,
        first_name="Member",
        last_name=suffix.replace("_", " ").title(),
    )
    return user


def _electronic_forms_make_form(tenant, owner, idx, *, status="published", department=None, schema=None, **extra):
    defaults = dict(
        tenant=tenant,
        title=f"Bulk Form {idx:02d}",
        slug=f"bulk-form-{idx:02d}",
        description=f"Generated form {idx:02d}",
        category="intake",
        status=status,
        version_number=1,
        published_at=timezone.now() if status == "published" else None,
        schema_json=schema if schema is not None else [
            {"key": "full_name", "label": "Full Name", "type": "short_text", "page": 1, "order": 10, "required": True},
        ],
        allow_web_intake=True,
        allow_mobile_intake=True,
        allow_anonymous_public=False,
        owner=owner,
        department=department,
    )
    defaults.update(extra)
    obj = ElectronicForm(**defaults)
    obj.full_clean()
    obj.save()
    return obj


def _electronic_forms_make_step(tenant, form_obj, *, order=10, name="Review Step", assignee_user=None, **extra):
    defaults = dict(
        tenant=tenant,
        form=form_obj,
        step_order=order,
        name=name,
        step_type="approval",
        assignment_mode="specific_user",
        assignee_user=assignee_user,
        on_approve_action="next_step",
        on_reject_action="reject_final",
        sla_hours=24,
        is_required=True,
        is_active=True,
    )
    defaults.update(extra)
    step = FormWorkflowStep(**defaults)
    step.full_clean()
    step.save()
    return step


def _electronic_forms_make_rule(tenant, form_obj, *, name="Doc Rule", trigger_event="manual", output_mode="create_draft", **extra):
    defaults = dict(
        tenant=tenant,
        form=form_obj,
        name=name,
        is_active=True,
        priority=100,
        trigger_event=trigger_event,
        output_mode=output_mode,
        output_format="html",
        title_pattern="Generated - {{submission_number}}",
    )
    defaults.update(extra)
    rule = FormDocumentRule(**defaults)
    rule.full_clean()
    rule.save()
    return rule


def _electronic_forms_measure_queries(client, url):
    # Warm up auth/session/template/lazy middleware caches before measuring.
    warm = client.get(url)
    assert warm.status_code == 200, f"Warmup GET {url} returned {warm.status_code}"
    with CaptureQueriesContext(connection) as ctx:
        resp = client.get(url)
    assert resp.status_code == 200, f"Measured GET {url} returned {resp.status_code}"
    return len(ctx.captured_queries), [q["sql"] for q in ctx.captured_queries]


def _electronic_forms_assert_no_template_leaks(html):
    assert "{#" not in html, "Raw Django comment opener '{#' leaked into HTML."
    assert "{% comment" not in html, "Raw '{% comment' tag leaked into HTML."
    assert "{% endcomment" not in html, "Raw '{% endcomment' tag leaked into HTML."


def _electronic_forms_reverse_sample(url_name):
    if url_name in ("electronic_form_public_intake", "electronic_form_kiosk_intake", "electronic_form_submission_resume"):
        return reverse(f"documents:{url_name}", args=["sample-token-abc123"])
    if any(
        token in url_name
        for token in (
            "_detail",
            "_edit",
            "_delete",
            "_builder",
            "_preview",
            "_publish",
            "_pause",
            "_archive",
            "_set_passcode",
            "_rotate_token",
            "_step_action",
            "_generate_doc",
            "_test_merge",
        )
    ):
        return reverse(f"documents:{url_name}", args=[1])
    return reverse(f"documents:{url_name}")


def _electronic_forms_form_post_data(**overrides):
    data = {
        "title": "Customer Intake Form",
        "slug": "customer-intake-form",
        "description": "Collect customer onboarding responses.",
        "category": "onboarding",
        "schema_json": json.dumps([
            {"key": "company_name", "label": "Company Name", "type": "short_text", "page": 1, "order": 10, "required": True},
        ]),
        "logic_rules_json": "[]",
        "theme_config_json": json.dumps({"layout_mode": "single_page", "show_progress_bar": True}),
        "accent_color": "#2563EB",
        "allow_web_intake": "on",
        "allow_mobile_intake": "on",
        "kiosk_auto_reset_seconds": "15",
        "kiosk_idle_timeout_seconds": "120",
        "rate_limit_per_hour": "30",
        "default_document_type": "general",
        "default_classification": "internal",
    }
    data.update(overrides)
    return data


# ---------------------------------------------------------------------------
# 1. URL reversal (L54) & LIVE_LINKS["13.15"] vs NavERP.md (L32)
# ---------------------------------------------------------------------------

def test_electronic_forms_all_38_url_names_reverse():
    assert len(ELECTRONIC_FORMS_URL_NAMES) == 38
    assert len(set(ELECTRONIC_FORMS_URL_NAMES)) == 38
    for url_name in ELECTRONIC_FORMS_URL_NAMES:
        resolved = _electronic_forms_reverse_sample(url_name)
        assert resolved.startswith("/"), f"{url_name} resolved to unexpected path: {resolved}"


def test_electronic_forms_live_links_match_naverp_and_return_200(admin_user):
    expected_links = {
        "Form Builder & Designer": "documents:electronic_form_list",
        "Electronic Form Submission": "documents:electronic_form_submission_list",
        "Form-Driven Document Generation": "documents:form_document_rule_list",
        "Form Workflow & Approval": "documents:form_approval_inbox",
        "Form Analytics & Reporting": "documents:electronic_form_analytics",
        "Workflow Step Blueprints": "documents:form_workflow_step_list",
    }
    assert "13.15" in LIVE_LINKS
    assert LIVE_LINKS["13.15"] == expected_links

    client = _electronic_forms_client(admin_user)
    for label, named_url in LIVE_LINKS["13.15"].items():
        url = reverse(named_url)
        resp = client.get(url)
        assert resp.status_code == 200, f"LIVE_LINKS['13.15'][{label!r}] ({named_url}) returned {resp.status_code}"
        _electronic_forms_assert_no_template_leaks(resp.content.decode("utf-8"))


# ---------------------------------------------------------------------------
# 2. ElectronicForm CRUD & actions
# ---------------------------------------------------------------------------

def test_electronic_forms_form_list_filters_pagination_empty_and_no_leaks(tenant_a, admin_user):
    dept_ops = OrgUnit.objects.create(tenant=tenant_a, kind="department", name="Operations")
    dept_fin = OrgUnit.objects.create(tenant=tenant_a, kind="department", name="Finance")

    _electronic_forms_make_form(tenant_a, admin_user, 1, status="published", category="vendor", department=dept_ops)
    for i in range(2, 18):
        _electronic_forms_make_form(
            tenant_a,
            admin_user,
            i,
            status="draft" if i % 2 == 0 else "paused",
            category="compliance" if i == 2 else "intake",
            department=dept_fin,
        )

    client = _electronic_forms_client(admin_user)
    list_url = reverse("documents:electronic_form_list")

    resp = client.get(list_url)
    assert resp.status_code == 200
    body = resp.content.decode("utf-8")
    _electronic_forms_assert_no_template_leaks(body)
    assert resp.context["total_count"] == 17
    assert len(resp.context["forms_list"]) == 15

    # Page 2 works (L9)
    p2 = client.get(list_url, {"page": "2"})
    assert p2.status_code == 200
    assert p2.context["page_obj"].number == 2
    assert len(p2.context["forms_list"]) == 2

    # Filters: q, status, category, department
    filtered = client.get(
        list_url,
        {"q": "Bulk Form 01", "status": "published", "category": "vendor", "department": str(dept_ops.pk)},
    )
    assert filtered.status_code == 200
    assert [f.slug for f in filtered.context["forms_list"]] == ["bulk-form-01"]

    # Junk FK param -> 200 (L11)
    junk = client.get(list_url, {"department": "abc", "status": "bogus", "category": "bogus"})
    assert junk.status_code == 200
    assert junk.context["total_count"] == 17

    # Empty state
    empty = client.get(list_url, {"q": "NO-SUCH-FORM-XYZ"})
    assert empty.status_code == 200
    assert empty.context["total_count"] == 0
    assert "No electronic forms match the current filters." in empty.content.decode("utf-8")


def test_electronic_forms_form_crud_detail_visibility_and_delete_guard(
    tenant_a,
    admin_user,
    electronic_forms_vendor_form,
    electronic_forms_workflow_step,
    electronic_forms_submission,
):
    admin_client = _electronic_forms_client(admin_user)
    member = _electronic_forms_make_member(tenant_a, "detail_viewer")
    member_client = _electronic_forms_client(member)

    # Create
    create_resp = admin_client.post(
        reverse("documents:electronic_form_create"),
        _electronic_forms_form_post_data(),
    )
    assert create_resp.status_code == 302
    created = ElectronicForm.objects.get(tenant=tenant_a, slug="customer-intake-form")
    assert created.owner_id == admin_user.pk
    assert create_resp.url == reverse("documents:electronic_form_detail", args=[created.pk])

    # Detail as admin shows DFWF- step number and full public_intake_url
    detail_url = reverse("documents:electronic_form_detail", args=[electronic_forms_vendor_form.pk])
    admin_detail = admin_client.get(detail_url)
    assert admin_detail.status_code == 200
    admin_html = admin_detail.content.decode("utf-8")
    assert electronic_forms_workflow_step.number.startswith("DFWF-")
    assert electronic_forms_workflow_step.number in admin_html
    expected_public_path = reverse("documents:electronic_form_public_intake", args=[electronic_forms_vendor_form.public_token])
    assert expected_public_path in admin_html
    assert admin_detail.context["public_intake_url"].endswith(expected_public_path)

    # Detail as member hides full public_intake_url / full token
    member_detail = member_client.get(detail_url)
    assert member_detail.status_code == 200
    member_html = member_detail.content.decode("utf-8")
    assert electronic_forms_vendor_form.public_token not in member_html
    assert member_detail.context["public_intake_url"] == ""
    assert "restricted to tenant admins" in member_html

    # Edit
    edit_resp = admin_client.post(
        reverse("documents:electronic_form_edit", args=[created.pk]),
        _electronic_forms_form_post_data(title="Customer Intake Form Revised"),
    )
    assert edit_resp.status_code == 302
    created.refresh_from_db()
    assert created.title == "Customer Intake Form Revised"

    # Delete is POST-only
    assert admin_client.get(reverse("documents:electronic_form_delete", args=[created.pk])).status_code == 405

    # Delete succeeds when no retained record declaration exists
    del_ok = admin_client.post(reverse("documents:electronic_form_delete", args=[created.pk]))
    assert del_ok.status_code == 302
    assert not ElectronicForm.objects.filter(pk=created.pk).exists()

    # Delete refused when submission has record_declaration (M18)
    doc = Document.objects.create(tenant=tenant_a, title="Retained Evidence", owner=admin_user)
    ver = DocumentVersion.objects.create(tenant=tenant_a, document=doc, version_label="1.0", author=admin_user)
    sched = RetentionSchedule.objects.create(tenant=tenant_a, name="7Y Records", code="EF-7Y-RET")
    decl = RecordDeclaration.objects.create(
        tenant=tenant_a,
        document=doc,
        version=ver,
        retention_schedule=sched,
        declared_by=admin_user,
    )
    electronic_forms_submission.record_declaration = decl
    electronic_forms_submission.save(update_fields=["record_declaration"])

    del_blocked = admin_client.post(
        reverse("documents:electronic_form_delete", args=[electronic_forms_vendor_form.pk]),
        follow=True,
    )
    assert del_blocked.status_code == 200
    assert ElectronicForm.objects.filter(pk=electronic_forms_vendor_form.pk).exists()
    assert "retained records" in del_blocked.content.decode("utf-8")


def test_electronic_forms_builder_get_and_save_json_guards(tenant_a, admin_user, electronic_forms_vendor_form):
    client = _electronic_forms_client(admin_user)
    get_resp = client.get(reverse("documents:electronic_form_builder", args=[electronic_forms_vendor_form.pk]))
    assert get_resp.status_code == 200

    save_url = reverse("documents:electronic_form_builder_save", args=[electronic_forms_vendor_form.pk])

    # Valid save preserves dict wrapper keys like "pages" (I10)
    payload = {
        "schema_json": {
            "pages": [{"number": 1, "title": "Identity"}, {"number": 2, "title": "Details"}],
            "meta": {"builder": "v2"},
            "fields": [
                {"key": "vendor_name", "label": "Vendor Name", "type": "short_text", "page": 1, "order": 10, "required": True},
                {"key": "extra_note", "label": "Extra Note", "type": "long_text", "page": 2, "order": 20, "required": False},
            ],
        },
        "logic_rules_json": [
            {
                "logic": "all_and",
                "conditions": [{"field": "vendor_name", "operator": "is_set"}],
                "action": "show",
                "target_field": "extra_note",
            }
        ],
        "theme_config_json": {"layout_mode": "multi_step_wizard", "redirect_url": "/documents/forms/"},
    }
    ok_resp = client.post(save_url, data=json.dumps(payload), content_type="application/json")
    assert ok_resp.status_code == 200
    assert ok_resp.json() == {"ok": True, "field_count": 2, "rule_count": 1}
    electronic_forms_vendor_form.refresh_from_db()
    assert isinstance(electronic_forms_vendor_form.schema_json, dict)
    assert electronic_forms_vendor_form.schema_json["pages"] == [
        {"number": 1, "title": "Identity"},
        {"number": 2, "title": "Details"},
    ]
    assert electronic_forms_vendor_form.schema_json["meta"] == {"builder": "v2"}

    # Bad JSON
    bad_json = client.post(save_url, data="{not-json", content_type="application/json")
    assert bad_json.status_code == 400
    assert bad_json.json()["ok"] is False

    # Unsafe redirect_url
    bad_redirect = dict(payload, theme_config_json={"layout_mode": "single_page", "redirect_url": "javascript:alert(1)"})
    r_redir = client.post(save_url, data=json.dumps(bad_redirect), content_type="application/json")
    assert r_redir.status_code == 400
    assert "redirect_url" in " ".join(r_redir.json()["errors"])

    # Unknown target_field in logic rules
    bad_target = dict(
        payload,
        logic_rules_json=[
            {"logic": "all_and", "conditions": [{"field": "vendor_name", "operator": "is_set"}], "action": "show", "target_field": "ghost_field"}
        ],
    )
    r_target = client.post(save_url, data=json.dumps(bad_target), content_type="application/json")
    assert r_target.status_code == 400
    assert "ghost_field" in " ".join(r_target.json()["errors"])


def test_electronic_forms_preview_safe_echo_and_no_persistence(tenant_a, admin_user, electronic_forms_vendor_form):
    client = _electronic_forms_client(admin_user)
    url = reverse("documents:electronic_form_preview", args=[electronic_forms_vendor_form.pk])

    assert client.get(url).status_code == 200
    before = ElectronicFormSubmission.objects.filter(tenant=tenant_a).count()

    xss_ssti = "<script>alert(1)</script> {{ 7*7 }}"
    post_resp = client.post(
        url,
        {
            "f_vendor_name": xss_ssti,
            "f_contact_email": "preview@example.com",
            "f_estimated_spend": "100",
        },
    )
    assert post_resp.status_code == 200
    html = post_resp.content.decode("utf-8")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "{{ 7*7 }}" in html
    assert "115" in html  # calculated buffer_estimate (100 * 1.15)
    assert ElectronicFormSubmission.objects.filter(tenant=tenant_a).count() == before


def test_electronic_forms_publish_pause_archive_lifecycle(tenant_a, admin_user):
    draft_form = _electronic_forms_make_form(tenant_a, admin_user, 90, status="draft")
    client = _electronic_forms_client(admin_user)

    # First publish (draft -> published keeps version 1)
    r1 = client.post(reverse("documents:electronic_form_publish", args=[draft_form.pk]))
    assert r1.status_code == 302
    draft_form.refresh_from_db()
    assert draft_form.status == "published"
    assert draft_form.version_number == 1
    assert draft_form.published_at is not None

    # Republish bumps version_number
    r2 = client.post(reverse("documents:electronic_form_publish", args=[draft_form.pk]))
    assert r2.status_code == 302
    draft_form.refresh_from_db()
    assert draft_form.version_number == 2
    audits = DocumentAuditTrail.objects.filter(tenant=tenant_a, action_type="form_published")
    assert audits.count() == 2

    # Pause & archive
    client.post(reverse("documents:electronic_form_pause", args=[draft_form.pk]))
    draft_form.refresh_from_db()
    assert draft_form.status == "paused"

    client.post(reverse("documents:electronic_form_archive", args=[draft_form.pk]))
    draft_form.refresh_from_db()
    assert draft_form.status == "archived"


def test_electronic_forms_set_passcode_set_mismatch_and_clear(tenant_a, admin_user, electronic_forms_vendor_form):
    client = _electronic_forms_client(admin_user)
    url = reverse("documents:electronic_form_set_passcode", args=[electronic_forms_vendor_form.pk])

    # Set passcode
    r_set = client.post(url, {"passcode": "SecurePass2027!", "confirm_passcode": "SecurePass2027!"})
    assert r_set.status_code == 302
    electronic_forms_vendor_form.refresh_from_db()
    assert electronic_forms_vendor_form.require_passcode is True
    assert electronic_forms_vendor_form.check_passcode("SecurePass2027!") is True

    # Mismatch re-renders detail inline with error (I20)
    r_mismatch = client.post(url, {"passcode": "OtherPass2027!", "confirm_passcode": "Mismatch2027!"})
    assert r_mismatch.status_code == 200
    assert "Passcodes do not match." in r_mismatch.content.decode("utf-8")
    electronic_forms_vendor_form.refresh_from_db()
    assert electronic_forms_vendor_form.check_passcode("SecurePass2027!") is True

    # Clear passcode
    r_clear = client.post(url, {"clear_passcode": "on"})
    assert r_clear.status_code == 302
    electronic_forms_vendor_form.refresh_from_db()
    assert electronic_forms_vendor_form.require_passcode is False
    assert electronic_forms_vendor_form.has_passcode is False


def test_electronic_forms_rotate_token_pop_once_reveal(tenant_a, admin_user, electronic_forms_vendor_form):
    client = _electronic_forms_client(admin_user)
    old_token = electronic_forms_vendor_form.public_token

    rot = client.post(reverse("documents:electronic_form_rotate_token", args=[electronic_forms_vendor_form.pk]))
    assert rot.status_code == 302
    electronic_forms_vendor_form.refresh_from_db()
    new_token = electronic_forms_vendor_form.public_token
    assert new_token != old_token

    # Pop-once reveal on redirect target (L25 — never via messages framework)
    first_get = client.get(rot.url)
    assert first_get.status_code == 200
    assert first_get.context["token_once"] == new_token
    assert "shown once" in first_get.content.decode("utf-8")
    msg_texts = [str(m) for m in first_get.context["messages"]]
    assert all(new_token not in msg for msg in msg_texts)

    # One-time reveal banner absent on refresh (admin intake link card still holds live URL)
    second_get = client.get(rot.url)
    assert second_get.status_code == 200
    assert second_get.context["token_once"] is None
    assert "shown once" not in second_get.content.decode("utf-8")

    # Old public link is dead, new one works
    anon = _electronic_forms_client()
    assert anon.get(reverse("documents:electronic_form_public_intake", args=[old_token])).status_code == 404
    assert anon.get(reverse("documents:electronic_form_public_intake", args=[new_token])).status_code == 200


# ---------------------------------------------------------------------------
# 3. ElectronicFormSubmission CRUD, workflow, doc gen, inbox, analytics, export
# ---------------------------------------------------------------------------

def test_electronic_forms_submission_list_filters_and_pagination(tenant_a, admin_user, electronic_forms_vendor_form):
    other_form = _electronic_forms_make_form(tenant_a, admin_user, 77, status="published")
    _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="submitted",
        response_data={"vendor_name": "Alpha Target", "contact_email": "alpha@example.com"},
        channel="kiosk",
        submitter_name="Alpha Target",
        submitter_email="alpha@example.com",
    )
    for i in range(16):
        _electronic_forms_build_submission(
            tenant=tenant_a,
            form_obj=other_form,
            status="approved" if i % 2 == 0 else "draft",
            response_data={"full_name": f"Person {i}"},
            channel="web",
            submitter_name=f"Person {i}",
            submitter_email=f"p{i}@example.com",
        )

    client = _electronic_forms_client(admin_user)
    url = reverse("documents:electronic_form_submission_list")

    r1 = client.get(url)
    assert r1.status_code == 200
    assert r1.context["total_count"] == 17
    assert len(r1.context["submissions"]) == 15

    r2 = client.get(url, {"page": "2"})
    assert r2.status_code == 200
    assert r2.context["page_obj"].number == 2
    assert len(r2.context["submissions"]) == 2

    today = timezone.localdate().isoformat()
    filtered = client.get(
        url,
        {
            "q": "Alpha Target",
            "form": str(electronic_forms_vendor_form.pk),
            "submission_channel": "kiosk",
            "status": "submitted",
            "validation_status": "valid",
            "date_from": today,
            "date_to": today,
        },
    )
    assert filtered.status_code == 200
    assert filtered.context["total_count"] == 1

    # Junk params -> 200
    junk = client.get(url, {"form": "xyz", "status": "nope", "submission_channel": "nope", "date_from": "not-a-date"})
    assert junk.status_code == 200
    assert junk.context["total_count"] == 17


def test_electronic_forms_submission_create_valid_and_invalid_warning(
    tenant_a,
    admin_user,
    electronic_forms_vendor_form,
):
    _electronic_forms_make_rule(
        tenant_a,
        electronic_forms_vendor_form,
        name="Auto On Submit Draft",
        trigger_event="on_submit",
        output_mode="create_draft",
    )
    client = _electronic_forms_client(admin_user)
    url = reverse("documents:electronic_form_submission_create")
    start_before = electronic_forms_vendor_form.start_count
    sub_before = electronic_forms_vendor_form.submission_count

    # Valid submission
    r_valid = client.post(
        url,
        {
            "form": str(electronic_forms_vendor_form.pk),
            "submission_channel": "internal_staff",
            "response_data_json": json.dumps({
                "vendor_name": "Valid Corp",
                "contact_email": "valid@corp.example",
                "estimated_spend": "200.00",
                "tax_exempt": False,
            }),
            "submitter_name": "Valid Staff",
            "submitter_email": "valid@corp.example",
        },
    )
    assert r_valid.status_code == 302
    sub_valid = ElectronicFormSubmission.objects.get(tenant=tenant_a, submitter_name="Valid Staff")
    assert sub_valid.validation_status == "valid"
    assert sub_valid.generated_draft_id is not None
    electronic_forms_vendor_form.refresh_from_db()
    assert electronic_forms_vendor_form.start_count == start_before + 1
    assert electronic_forms_vendor_form.submission_count == sub_before + 1
    assert DocumentAuditTrail.objects.filter(
        tenant=tenant_a, action_type="form_submitted", details_json__submission_number=sub_valid.number
    ).exists()

    # Invalid submission shows warning message (M4)
    r_invalid = client.post(
        url,
        {
            "form": str(electronic_forms_vendor_form.pk),
            "submission_channel": "internal_staff",
            "response_data_json": json.dumps({"vendor_name": ""}),
            "submitter_name": "Invalid Staff",
            "submitter_email": "invalid@corp.example",
        },
        follow=True,
    )
    assert r_invalid.status_code == 200
    assert "validation error(s)" in r_invalid.content.decode("utf-8")
    electronic_forms_vendor_form.refresh_from_db()
    assert electronic_forms_vendor_form.start_count == start_before + 2
    assert electronic_forms_vendor_form.submission_count == sub_before + 2


def test_electronic_forms_submission_detail_zero_false_version_and_integrity(
    tenant_a,
    admin_user,
    electronic_forms_vendor_form,
):
    doc = Document.objects.create(tenant=tenant_a, title="Generated Spec", owner=admin_user)
    ver = DocumentVersion.objects.create(tenant=tenant_a, document=doc, version_label="2.1", author=admin_user)
    sub = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="submitted",
        response_data={
            "vendor_name": "Zero False LLC",
            "contact_email": "zf@example.com",
            "estimated_spend": 0,
            "tax_exempt": False,
        },
        completion_seconds=0,
        submitter_name="Zero Tester",
    )
    sub.generated_document = doc
    sub.generated_version = ver
    sub.save(update_fields=["generated_document", "generated_version"])

    client = _electronic_forms_client(admin_user)
    url = reverse("documents:electronic_form_submission_detail", args=[sub.pk])
    resp = client.get(url)
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")

    # I18: literal 0 and False, NOT em-dash
    assert re.search(r"<td[^>]*>0</td>", html), "Expected literal '0' rendered for numeric zero response."
    assert re.search(r"<td[^>]*>False</td>", html), "Expected literal 'False' rendered for boolean false response."
    assert "0s" in html

    # M7: links generated_version
    ver_url = reverse("documents:document_version_detail", args=[ver.pk])
    assert ver_url in html
    assert "v2.1" in html

    # Integrity verified
    assert resp.context["integrity_valid"] is True
    assert "Verified" in html

    # Tampering triggers mismatch
    ElectronicFormSubmission.objects.filter(pk=sub.pk).update(
        response_data_json={"vendor_name": "Tampered Corp", "contact_email": "zf@example.com"}
    )
    tampered = client.get(url)
    assert tampered.context["integrity_valid"] is False
    assert "Mismatch" in tampered.content.decode("utf-8")


def test_electronic_forms_submission_edit_status_guards_c4(
    tenant_a,
    admin_user,
    electronic_forms_vendor_form,
):
    client = _electronic_forms_client(admin_user)

    for allowed_status in ("draft", "changes_requested"):
        sub = _electronic_forms_build_submission(
            tenant=tenant_a,
            form_obj=electronic_forms_vendor_form,
            status=allowed_status,
            response_data={"vendor_name": f"Edit {allowed_status}", "contact_email": "ok@example.com"},
        )
        edit_url = reverse("documents:electronic_form_submission_edit", args=[sub.pk])
        assert client.get(edit_url).status_code == 200
        post_resp = client.post(
            edit_url,
            {
                "submission_channel": "web",
                "response_data_json": json.dumps({"vendor_name": f"Updated {allowed_status}", "contact_email": "ok@example.com"}),
                "notes": "Updated note",
            },
        )
        assert post_resp.status_code == 302
        sub.refresh_from_db()
        assert sub.response_data_json["vendor_name"] == f"Updated {allowed_status}"

    for blocked_status in ("submitted", "approved", "completed"):
        sub = _electronic_forms_build_submission(
            tenant=tenant_a,
            form_obj=electronic_forms_vendor_form,
            status=blocked_status,
            response_data={"vendor_name": f"Locked {blocked_status}", "contact_email": "ok@example.com"},
        )
        edit_url = reverse("documents:electronic_form_submission_edit", args=[sub.pk])
        r = client.get(edit_url)
        assert r.status_code == 302
        assert r.url == reverse("documents:electronic_form_submission_detail", args=[sub.pk])


def test_electronic_forms_submission_delete_post_only_and_floor_m1(
    tenant_a,
    admin_user,
    electronic_forms_vendor_form,
):
    client = _electronic_forms_client(admin_user)
    sub_zero = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="submitted",
        response_data={"vendor_name": "Floor Co", "contact_email": "f@example.com"},
    )
    ElectronicForm.objects.filter(pk=electronic_forms_vendor_form.pk).update(submission_count=0)
    del_url = reverse("documents:electronic_form_submission_delete", args=[sub_zero.pk])
    assert client.get(del_url).status_code == 405
    assert client.post(del_url).status_code == 302
    assert not ElectronicFormSubmission.objects.filter(pk=sub_zero.pk).exists()
    electronic_forms_vendor_form.refresh_from_db()
    assert electronic_forms_vendor_form.submission_count == 0

    # Decrement from 3 -> 2
    sub_counted = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="submitted",
        response_data={"vendor_name": "Dec Co", "contact_email": "d@example.com"},
    )
    ElectronicForm.objects.filter(pk=electronic_forms_vendor_form.pk).update(submission_count=3)
    client.post(reverse("documents:electronic_form_submission_delete", args=[sub_counted.pk]))
    electronic_forms_vendor_form.refresh_from_db()
    assert electronic_forms_vendor_form.submission_count == 2


def test_electronic_forms_step_action_routing_rules_and_terminal_guards_c3(tenant_a, admin_user):
    form_obj = _electronic_forms_make_form(tenant_a, admin_user, 50, status="published")
    _electronic_forms_make_step(tenant_a, form_obj, order=10, name="Step 1", assignee_user=admin_user, on_approve_action="next_step", on_reject_action="return_to_submitter")
    _electronic_forms_make_step(tenant_a, form_obj, order=20, name="Step 2", assignee_user=admin_user, on_approve_action="jump_to_step", on_approve_target_step=40, on_reject_action="return_to_step", on_reject_target_step=10)
    _electronic_forms_make_step(tenant_a, form_obj, order=30, name="Skipped Step", assignee_user=admin_user, on_approve_action="next_step")
    _electronic_forms_make_step(tenant_a, form_obj, order=40, name="Final Gate", assignee_user=admin_user, on_approve_action="complete", on_reject_action="reject_final")

    _electronic_forms_make_rule(tenant_a, form_obj, name="On Step Approved", trigger_event="on_step_approved")
    _electronic_forms_make_rule(tenant_a, form_obj, name="On Approval Complete", trigger_event="on_approval_complete")

    client = _electronic_forms_client(admin_user)

    # 1 -> 2 -> jump_to_step 40 -> approved (fires on_step_approved & on_approval_complete)
    sub = _electronic_forms_build_submission(
        tenant=tenant_a, form_obj=form_obj, status="pending_approval", response_data={"full_name": "Alice"}
    )
    sub.current_step_order = 10
    sub.save(update_fields=["current_step_order"])
    action_url = reverse("documents:electronic_form_submission_step_action", args=[sub.pk])

    client.post(action_url, {"decision": "approve", "comment": "Step 1 ok"})
    sub.refresh_from_db()
    assert sub.status == "pending_approval"
    assert sub.current_step_order == 20
    assert DocumentDraft.objects.filter(tenant=tenant_a, title__contains=sub.number).count() == 1

    # Return to step 10 (active)
    client.post(action_url, {"decision": "reject", "comment": "Back to 10"})
    sub.refresh_from_db()
    assert sub.status == "pending_approval"
    assert sub.current_step_order == 10

    # Return to submitter
    client.post(action_url, {"decision": "reject", "comment": "Fix info"})
    sub.refresh_from_db()
    assert sub.status == "changes_requested"

    # Request changes allowed from pending_approval
    sub.status = "pending_approval"
    sub.current_step_order = 20
    sub.save(update_fields=["status", "current_step_order"])
    client.post(action_url, {"decision": "request_changes", "comment": "Clarify"})
    sub.refresh_from_db()
    assert sub.status == "changes_requested"

    # Approve from step 20 jumps directly to 40 (skipping 30)
    client.post(action_url, {"decision": "approve", "comment": "Jump to 40"})
    sub.refresh_from_db()
    assert sub.current_step_order == 40
    assert sub.status == "pending_approval"

    # Return to missing/inactive target falls back to changes_requested
    FormWorkflowStep.objects.filter(tenant=tenant_a, form=form_obj, step_order=40).update(
        on_reject_action="return_to_step", on_reject_target_step=999
    )
    client.post(action_url, {"decision": "reject", "comment": "Missing target"})
    sub.refresh_from_db()
    assert sub.status == "changes_requested"

    # Final approve triggers both on_step_approved and on_approval_complete
    drafts_before = DocumentDraft.objects.filter(tenant=tenant_a).count()
    client.post(action_url, {"decision": "approve", "comment": "Final approval"})
    sub.refresh_from_db()
    assert sub.status == "approved"
    assert sub.current_step_order == 0
    assert sub.completed_at is not None
    assert DocumentDraft.objects.filter(tenant=tenant_a).count() == drafts_before + 2

    # Mark completed
    client.post(action_url, {"decision": "complete", "comment": "Done"})
    sub.refresh_from_db()
    assert sub.status == "completed"

    # Illegal terminal mutations rejected (C3)
    for bad_action in ("approve", "reject", "request_changes", "complete", "withdraw"):
        r = client.post(action_url, {"decision": bad_action}, follow=True)
        assert r.status_code == 200
        sub.refresh_from_db()
        assert sub.status == "completed"

    # Withdraw from draft -> withdrawn, then reject mutation refused
    draft_sub = _electronic_forms_build_submission(
        tenant=tenant_a, form_obj=form_obj, status="draft", response_data={"full_name": "Bob"}
    )
    w_url = reverse("documents:electronic_form_submission_step_action", args=[draft_sub.pk])
    client.post(w_url, {"decision": "withdraw"})
    draft_sub.refresh_from_db()
    assert draft_sub.status == "withdrawn"
    client.post(w_url, {"decision": "approve"})
    draft_sub.refresh_from_db()
    assert draft_sub.status == "withdrawn"


def test_electronic_forms_submission_generate_doc_and_duplicate_guard_i7(
    tenant_a,
    admin_user,
    electronic_forms_submission,
    electronic_forms_doc_rule,
):
    client = _electronic_forms_client(admin_user)
    url = reverse("documents:electronic_form_submission_generate_doc", args=[electronic_forms_submission.pk])

    r1 = client.post(url, {"rule_id": str(electronic_forms_doc_rule.pk)}, follow=True)
    assert r1.status_code == 200
    electronic_forms_submission.refresh_from_db()
    assert electronic_forms_submission.generated_draft_id is not None
    draft_count_after_first = DocumentDraft.objects.filter(tenant=tenant_a).count()

    # Second run skips duplicate draft (I7)
    r2 = client.post(url, {"rule_id": str(electronic_forms_doc_rule.pk)}, follow=True)
    assert r2.status_code == 200
    assert "already generated" in r2.content.decode("utf-8")
    assert DocumentDraft.objects.filter(tenant=tenant_a).count() == draft_count_after_first


def test_electronic_forms_approval_inbox_filters_and_live_sla_badge(
    tenant_a,
    admin_user,
    electronic_forms_vendor_form,
    electronic_forms_workflow_step,
):
    overdue_sub = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="pending_approval",
        response_data={"vendor_name": "Late Vendor", "contact_email": "late@example.com"},
        submitter_name="Late Vendor",
    )
    overdue_sub.current_step_order = electronic_forms_workflow_step.step_order
    overdue_sub.submitted_at = timezone.now() - timedelta(hours=72)
    overdue_sub.save(update_fields=["current_step_order", "submitted_at"])

    fresh_sub = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="changes_requested",
        response_data={"vendor_name": "Fresh Vendor", "contact_email": "fresh@example.com"},
        submitter_name="Fresh Vendor",
    )
    fresh_sub.current_step_order = electronic_forms_workflow_step.step_order
    fresh_sub.submitted_at = timezone.now() - timedelta(hours=1)
    fresh_sub.save(update_fields=["current_step_order", "submitted_at"])

    client = _electronic_forms_client(admin_user)
    url = reverse("documents:form_approval_inbox")
    resp = client.get(url)
    assert resp.status_code == 200
    assert resp.context["overdue_count"] == 1
    assert "Overdue" in resp.content.decode("utf-8")

    filtered = client.get(url, {"status": "changes_requested", "q": "Fresh Vendor", "form": str(electronic_forms_vendor_form.pk)})
    assert filtered.status_code == 200
    assert [row["submission"].pk for row in filtered.context["queue"]] == [fresh_sub.pk]


def test_electronic_forms_analytics_group_by_null_dash_and_date_suppression_i14(tenant_a, admin_user):
    empty_schema_form = _electronic_forms_make_form(tenant_a, admin_user, 61, status="published", schema=[])
    ElectronicForm.objects.filter(pk=empty_schema_form.pk).update(view_count=10, start_count=5, submission_count=1)
    empty_schema_form.refresh_from_db()

    _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=empty_schema_form,
        status="submitted",
        response_data={},
        channel="kiosk",
        completion_seconds=None,
    )

    client = _electronic_forms_client(admin_user)
    url = reverse("documents:electronic_form_analytics")

    resp = client.get(url, {"form": str(empty_schema_form.pk)})
    assert resp.status_code == 200
    analytics = resp.context["analytics"]
    assert analytics["total_views"] == 10
    assert analytics["total_starts"] == 5
    assert analytics["submitted_count"] == 1
    assert analytics["conversion_pct"] == 20.0
    assert analytics["avg_completion_seconds"] is None
    assert analytics["avg_field_completion_pct"] is None
    assert analytics["channel_rows"] == [{"code": "kiosk", "label": "Kiosk Station", "count": 1, "badge": "badge-amber"}]
    assert analytics["status_rows"][0]["code"] == "submitted"
    html = resp.content.decode("utf-8")
    assert "Avg Time" in html and "—" in html
    assert "0s" not in html

    # Date filter suppresses conversion_pct (I14)
    today = timezone.localdate().isoformat()
    dated = client.get(url, {"form": str(empty_schema_form.pk), "date_from": today, "date_to": today})
    assert dated.status_code == 200
    assert dated.context["analytics"]["conversion_pct"] is None
    assert dated.context["analytics"]["conversion_suppressed_by_date"] is True
    assert "Conversion % is hidden when a date range is active" in dated.content.decode("utf-8")


def test_electronic_forms_submission_export_csv_json_and_all_filters_i5(
    tenant_a,
    admin_user,
    electronic_forms_vendor_form,
):
    _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="submitted",
        response_data={"vendor_name": "+cmd|' /C calc'!A0", "contact_email": "evil@example.com"},
        channel="web",
        submitter_name="=SUM(A1:A2)",
        submitter_email="evil@example.com",
    )

    client = _electronic_forms_client(admin_user)
    url = reverse("documents:electronic_form_submission_export")

    # CSV neutralizes formula injection
    csv_resp = client.get(url, {"format": "csv"})
    assert csv_resp.status_code == 200
    assert csv_resp["Cache-Control"] == "no-store, private"
    assert csv_resp["X-Content-Type-Options"] == "nosniff"
    rows = list(csv.reader(io.StringIO(csv_resp.content.decode("utf-8"))))
    assert len(rows) == 2
    assert rows[1][6] == "'=SUM(A1:A2)"

    # JSON export respects filters
    today = timezone.localdate().isoformat()
    json_resp = client.get(
        url,
        {
            "format": "json",
            "form": str(electronic_forms_vendor_form.pk),
            "submission_channel": "web",
            "status": "submitted",
            "validation_status": "valid",
            "date_from": today,
            "date_to": today,
        },
    )
    assert json_resp.status_code == 200
    payload = json.loads(json_resp.content.decode("utf-8"))
    assert len(payload) == 1
    assert payload[0]["submitter_name"] == "=SUM(A1:A2)"

    # ?q=NOMATCH returns empty rows in both CSV & JSON (I5)
    nomatch_csv = list(csv.reader(io.StringIO(client.get(url, {"format": "csv", "q": "NOMATCH"}).content.decode("utf-8"))))
    assert len(nomatch_csv) == 1
    nomatch_json = json.loads(client.get(url, {"format": "json", "q": "NOMATCH"}).content.decode("utf-8"))
    assert nomatch_json == []


# ---------------------------------------------------------------------------
# 4. Public intake, kiosk intake & resume round-trip
# ---------------------------------------------------------------------------

def test_electronic_forms_public_intake_echo_tailwind_and_ownerless_c1(
    tenant_a,
    electronic_forms_protected_form,
    electronic_forms_ownerless_form,
):
    anon = _electronic_forms_client()
    prot_url = reverse("documents:electronic_form_public_intake", args=[electronic_forms_protected_form.public_token])

    get_resp = anon.get(prot_url)
    assert get_resp.status_code == 200
    assert "no-store" in get_resp["Cache-Control"] and "private" in get_resp["Cache-Control"]
    assert get_resp["Referrer-Policy"] == "no-referrer"
    assert get_resp["X-Robots-Tag"] == "noindex, nofollow"
    html = get_resp.content.decode("utf-8")
    # C6: Tailwind CDN + dark-mode script present
    assert "https://cdn.tailwindcss.com" in html
    assert "naverp.ui" in html

    # Unlock passcode gate
    unlock = anon.post(prot_url, {"_gate": "passcode", "passcode": ELECTRONIC_FORMS_PASSCODE})
    assert unlock.status_code == 200
    assert "id_consent_captured" in unlock.content.decode("utf-8")

    # Submit with missing required field -> echoes submitter_name, submitter_email, consent_captured (I19)
    err_resp = anon.post(
        prot_url,
        {
            "save_action": "submit",
            "submitter_name": "Jane Echo",
            "submitter_email": "jane@echo.example",
            "consent_captured": "on",
            "f_full_name": "",
            "f_attestation_email": "jane@echo.example",
        },
    )
    assert err_resp.status_code == 200
    err_html = err_resp.content.decode("utf-8")
    assert 'value="Jane Echo"' in err_html
    assert 'value="jane@echo.example"' in err_html
    assert re.search(r'id="id_consent_captured"[^>]*checked', err_html)

    # Ownerless form (owner=None) + active create_draft rule returns 200 without 500 (C1)
    _electronic_forms_make_rule(
        tenant_a,
        electronic_forms_ownerless_form,
        name="Ownerless Draft Rule",
        trigger_event="on_submit",
        output_mode="create_draft",
    )
    ownerless_url = reverse("documents:electronic_form_public_intake", args=[electronic_forms_ownerless_form.public_token])
    ownerless_resp = anon.post(
        ownerless_url,
        {
            "save_action": "submit",
            "f_subject": "Anonymous Public Hello",
            "submitter_name": "Anon Sender",
        },
    )
    assert ownerless_resp.status_code == 200
    assert "submission received" in ownerless_resp.content.decode("utf-8").lower()
    assert ElectronicFormSubmission.objects.filter(tenant=tenant_a, form=electronic_forms_ownerless_form).count() == 1
    assert DocumentDraft.objects.filter(tenant=tenant_a).count() == 0


def test_electronic_forms_kiosk_intake_auth_and_save_draft_disabled_i3(
    tenant_a,
    admin_user,
    electronic_forms_kiosk_form,
):
    kiosk_url = reverse("documents:electronic_form_kiosk_intake", args=[electronic_forms_kiosk_form.public_token])

    # Anonymous gets 404 when allow_anonymous_public=False
    assert _electronic_forms_client().get(kiosk_url).status_code == 404

    client = _electronic_forms_client(admin_user)
    g = client.get(kiosk_url)
    assert g.status_code == 200
    assert "Kiosk Mode" in g.content.decode("utf-8")

    # Posting save_action=save_draft in kiosk submits instead of saving draft (I3)
    p = client.post(
        kiosk_url,
        {
            "save_action": "save_draft",
            "f_visitor_name": "Guest One",
            "f_host_name": "Host A",
        },
    )
    assert p.status_code == 200
    sub = ElectronicFormSubmission.objects.get(tenant=tenant_a, form=electronic_forms_kiosk_form)
    assert sub.status == "submitted"
    assert sub.submission_channel == "kiosk"
    assert not sub.resume_token_hash


def test_electronic_forms_resume_round_trip(tenant_a, electronic_forms_vendor_form):
    anon = _electronic_forms_client()
    intake_url = reverse("documents:electronic_form_public_intake", args=[electronic_forms_vendor_form.public_token])

    # Save draft -> receive raw resume token once
    save_resp = anon.post(
        intake_url,
        {
            "save_action": "save_draft",
            "submitter_name": "Draft User",
            "submitter_email": "draft@example.com",
            "f_vendor_name": "Partial Vendor",
        },
    )
    assert save_resp.status_code == 200
    raw_token = save_resp.context["resume_token_once"]
    assert raw_token
    resume_url = reverse("documents:electronic_form_submission_resume", args=[raw_token])

    # GET pre-populates saved values
    g = anon.get(resume_url)
    assert g.status_code == 200
    assert "no-store" in g["Cache-Control"] and "private" in g["Cache-Control"]
    assert 'value="Partial Vendor"' in g.content.decode("utf-8")

    # POST save_draft updates last_field_interacted
    update_draft = anon.post(
        resume_url,
        {
            "save_action": "save_draft",
            "last_field_interacted": "contact_email",
            "f_vendor_name": "Updated Partial Vendor",
            "f_contact_email": "draft@vendor.example",
        },
    )
    assert update_draft.status_code == 200
    sub = ElectronicFormSubmission.objects.get(tenant=tenant_a, form=electronic_forms_vendor_form)
    assert sub.status == "draft"
    assert sub.last_field_interacted == "contact_email"

    # POST submit completes submission & clears resume token
    finish = anon.post(
        resume_url,
        {
            "save_action": "submit",
            "f_vendor_name": "Final Vendor",
            "f_contact_email": "final@vendor.example",
        },
    )
    assert finish.status_code == 200
    assert finish.context["submitted_ok"] is True
    sub.refresh_from_db()
    assert sub.status == "submitted"
    assert sub.resume_token_hash is None

    # Replay GET returns 404
    assert anon.get(resume_url).status_code == 404


# ---------------------------------------------------------------------------
# 5. FormDocumentRule CRUD & test_merge dry-run (I8, no SSTI/XSS)
# ---------------------------------------------------------------------------

def test_electronic_forms_document_rule_crud_literal_token_and_test_merge(
    tenant_a,
    admin_user,
    electronic_forms_vendor_form,
):
    tpl = DocumentTemplate.objects.create(
        tenant=tenant_a,
        name="Vendor Merge Template",
        content="<p>Hello {{vendor_name}}! <script>bad()</script> {{ 7*7 }}</p>",
        owner=admin_user,
    )
    sub = _electronic_forms_build_submission(
        tenant=tenant_a,
        form_obj=electronic_forms_vendor_form,
        status="submitted",
        response_data={"vendor_name": "<script>alert(1)</script>", "contact_email": "xss@example.com"},
        submitter_name="XSS Tester",
    )

    client = _electronic_forms_client(admin_user)

    # Create
    create_resp = client.post(
        reverse("documents:form_document_rule_create"),
        {
            "form": str(electronic_forms_vendor_form.pk),
            "name": "Vendor Safe Merge Rule",
            "is_active": "on",
            "priority": "10",
            "trigger_event": "manual",
            "output_mode": "create_draft",
            "output_format": "html",
            "template": str(tpl.pk),
            "title_pattern": "Merge - {{vendor_name}}",
            "condition_json": "{}",
            "field_mapping_json": "{}",
            "conditional_sections_json": "[]",
            "metadata_mapping_json": "{}",
            "target_document_type": "general",
            "target_classification": "internal",
        },
    )
    assert create_resp.status_code == 302
    rule = FormDocumentRule.objects.get(tenant=tenant_a, name="Vendor Safe Merge Rule")

    # List displays literal <code>{{token}}</code> (I8)
    list_resp = client.get(reverse("documents:form_document_rule_list"))
    assert list_resp.status_code == 200
    assert "<code>{{token}}</code>" in list_resp.content.decode("utf-8")

    # Edit
    edit_resp = client.post(
        reverse("documents:form_document_rule_edit", args=[rule.pk]),
        {
            "form": str(electronic_forms_vendor_form.pk),
            "name": "Vendor Safe Merge Rule v2",
            "is_active": "on",
            "priority": "20",
            "trigger_event": "manual",
            "output_mode": "create_draft",
            "output_format": "html",
            "template": str(tpl.pk),
            "title_pattern": "Merge v2 - {{vendor_name}}",
            "condition_json": "{}",
            "field_mapping_json": "{}",
            "conditional_sections_json": "[]",
            "metadata_mapping_json": "{}",
            "target_document_type": "general",
            "target_classification": "internal",
        },
    )
    assert edit_resp.status_code == 302
    rule.refresh_from_db()
    assert rule.name == "Vendor Safe Merge Rule v2"

    # Dry-run test_merge escapes <script> and leaves {{ 7*7 }} literal (no SSTI, no DB write)
    drafts_before = DocumentDraft.objects.filter(tenant=tenant_a).count()
    docs_before = Document.objects.filter(tenant=tenant_a).count()
    merge_resp = client.post(
        reverse("documents:form_document_rule_test_merge", args=[rule.pk]),
        {"submission_id": str(sub.pk)},
    )
    assert merge_resp.status_code == 200
    preview = merge_resp.context["merge_preview"]
    assert "<script>" not in preview["content"]
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in preview["content"]
    assert "{{ 7*7 }}" in preview["content"]
    assert DocumentDraft.objects.filter(tenant=tenant_a).count() == drafts_before
    assert Document.objects.filter(tenant=tenant_a).count() == docs_before

    # Delete (POST-only)
    del_url = reverse("documents:form_document_rule_delete", args=[rule.pk])
    assert client.get(del_url).status_code == 405
    assert client.post(del_url).status_code == 302
    assert not FormDocumentRule.objects.filter(pk=rule.pk).exists()


# ---------------------------------------------------------------------------
# 6. FormWorkflowStep CRUD & reorder
# ---------------------------------------------------------------------------

def test_electronic_forms_workflow_step_crud_and_reorder(tenant_a, admin_user, electronic_forms_vendor_form):
    client = _electronic_forms_client(admin_user)

    # Create step A
    r_create = client.post(
        reverse("documents:form_workflow_step_create"),
        {
            "form": str(electronic_forms_vendor_form.pk),
            "step_order": "10",
            "name": "Initial Check",
            "step_type": "review",
            "assignment_mode": "specific_user",
            "assignee_user": str(admin_user.pk),
            "condition_json": "{}",
            "on_approve_action": "next_step",
            "on_reject_action": "reject_final",
            "sla_hours": "12",
            "is_required": "on",
            "is_active": "on",
        },
    )
    assert r_create.status_code == 302
    step_a = FormWorkflowStep.objects.get(tenant=tenant_a, name="Initial Check")
    step_b = _electronic_forms_make_step(tenant_a, electronic_forms_vendor_form, order=20, name="Second Check", assignee_user=admin_user)

    # Edit step A
    r_edit = client.post(
        reverse("documents:form_workflow_step_edit", args=[step_a.pk]),
        {
            "form": str(electronic_forms_vendor_form.pk),
            "step_order": "10",
            "name": "Initial Check Edited",
            "step_type": "review",
            "assignment_mode": "specific_user",
            "assignee_user": str(admin_user.pk),
            "condition_json": "{}",
            "on_approve_action": "next_step",
            "on_reject_action": "reject_final",
            "sla_hours": "12",
            "is_required": "on",
            "is_active": "on",
        },
    )
    assert r_edit.status_code == 302
    step_a.refresh_from_db()
    assert step_a.name == "Initial Check Edited"

    reorder_url = reverse("documents:form_workflow_step_reorder")
    safe_next = reverse("documents:form_workflow_step_list")

    # Down swap (safe internal next redirect)
    r_down = client.post(reorder_url, {"step_id": str(step_a.pk), "direction": "down", "next": safe_next})
    assert r_down.status_code == 302
    assert r_down.url == safe_next
    step_a.refresh_from_db()
    step_b.refresh_from_db()
    assert (step_a.step_order, step_b.step_order) == (20, 10)

    # Up swap (unsafe external next redirect rejected -> falls back to step detail)
    r_up = client.post(reorder_url, {"step_id": str(step_a.pk), "direction": "up", "next": "https://evil.example/steal"})
    assert r_up.status_code == 302
    assert r_up.url == reverse("documents:form_workflow_step_detail", args=[step_a.pk])
    step_a.refresh_from_db()
    step_b.refresh_from_db()
    assert (step_a.step_order, step_b.step_order) == (10, 20)

    # Equal-order renumber cleanly by multiples of 10 before swapping
    FormWorkflowStep.objects.filter(pk__in=[step_a.pk, step_b.pk]).update(step_order=10)
    client.post(reorder_url, {"step_id": str(step_a.pk), "direction": "down"})
    step_a.refresh_from_db()
    step_b.refresh_from_db()
    assert step_a.step_order != step_b.step_order
    assert (step_b.step_order, step_a.step_order) == (10, 20)

    # Delete (POST-only)
    del_url = reverse("documents:form_workflow_step_delete", args=[step_b.pk])
    assert client.get(del_url).status_code == 405
    assert client.post(del_url).status_code == 302
    assert not FormWorkflowStep.objects.filter(pk=step_b.pk).exists()


# ---------------------------------------------------------------------------
# 7. L58 Row-Count Invariance N+1 checks (CaptureQueriesContext, delta == 0)
# ---------------------------------------------------------------------------

def test_electronic_forms_n_plus_one_form_list(tenant_a, admin_user):
    client = _electronic_forms_client(admin_user)
    url = reverse("documents:electronic_form_list")

    for i in range(4):
        dept = OrgUnit.objects.create(tenant=tenant_a, kind="department", name=f"N1 Dept {i}")
        _electronic_forms_make_form(tenant_a, admin_user, i, department=dept)
    q_n, sql_n = _electronic_forms_measure_queries(client, url)

    for i in range(4, 8):
        dept = OrgUnit.objects.create(tenant=tenant_a, kind="department", name=f"N1 Dept {i}")
        _electronic_forms_make_form(tenant_a, admin_user, i, department=dept)
    q_2n, sql_2n = _electronic_forms_measure_queries(client, url)

    assert q_2n - q_n == 0, f"electronic_form_list N+1: N=4 -> {q_n}, 2N=8 -> {q_2n}\nExtra: {sql_2n[len(sql_n):]}"


def test_electronic_forms_n_plus_one_submission_list(tenant_a, admin_user):
    client = _electronic_forms_client(admin_user)
    url = reverse("documents:electronic_form_submission_list")

    for i in range(4):
        f = _electronic_forms_make_form(tenant_a, admin_user, 100 + i)
        u = _electronic_forms_make_member(tenant_a, f"sub_n1_{i}")
        doc = Document.objects.create(tenant=tenant_a, title=f"Sub Doc {i}", owner=admin_user)
        sub = _electronic_forms_build_submission(
            tenant=tenant_a, form_obj=f, status="submitted", response_data={"full_name": f"U{i}"}, submitter_user=u, submitter_name=""
        )
        sub.generated_document = doc
        sub.save(update_fields=["generated_document"])
    q_n, sql_n = _electronic_forms_measure_queries(client, url)

    for i in range(4, 8):
        f = _electronic_forms_make_form(tenant_a, admin_user, 100 + i)
        u = _electronic_forms_make_member(tenant_a, f"sub_n1_{i}")
        doc = Document.objects.create(tenant=tenant_a, title=f"Sub Doc {i}", owner=admin_user)
        sub = _electronic_forms_build_submission(
            tenant=tenant_a, form_obj=f, status="submitted", response_data={"full_name": f"U{i}"}, submitter_user=u, submitter_name=""
        )
        sub.generated_document = doc
        sub.save(update_fields=["generated_document"])
    q_2n, sql_2n = _electronic_forms_measure_queries(client, url)

    assert q_2n - q_n == 0, f"electronic_form_submission_list N+1: N=4 -> {q_n}, 2N=8 -> {q_2n}\nExtra: {sql_2n[len(sql_n):]}"


def test_electronic_forms_n_plus_one_approval_inbox(tenant_a, admin_user):
    client = _electronic_forms_client(admin_user)
    url = reverse("documents:form_approval_inbox")

    for i in range(4):
        f = _electronic_forms_make_form(tenant_a, admin_user, 200 + i)
        _electronic_forms_make_step(tenant_a, f, order=10, name=f"Inbox Step {i}", assignee_user=admin_user)
        u = _electronic_forms_make_member(tenant_a, f"inbox_n1_{i}")
        sub = _electronic_forms_build_submission(
            tenant=tenant_a, form_obj=f, status="pending_approval", response_data={"full_name": f"I{i}"}, submitter_user=u, submitter_name=""
        )
        sub.current_step_order = 10
        sub.save(update_fields=["current_step_order"])
    q_n, sql_n = _electronic_forms_measure_queries(client, url)

    for i in range(4, 8):
        f = _electronic_forms_make_form(tenant_a, admin_user, 200 + i)
        _electronic_forms_make_step(tenant_a, f, order=10, name=f"Inbox Step {i}", assignee_user=admin_user)
        u = _electronic_forms_make_member(tenant_a, f"inbox_n1_{i}")
        sub = _electronic_forms_build_submission(
            tenant=tenant_a, form_obj=f, status="pending_approval", response_data={"full_name": f"I{i}"}, submitter_user=u, submitter_name=""
        )
        sub.current_step_order = 10
        sub.save(update_fields=["current_step_order"])
    q_2n, sql_2n = _electronic_forms_measure_queries(client, url)

    assert q_2n - q_n == 0, f"form_approval_inbox N+1: N=4 -> {q_n}, 2N=8 -> {q_2n}\nExtra: {sql_2n[len(sql_n):]}"


def test_electronic_forms_n_plus_one_document_rule_list(tenant_a, admin_user):
    client = _electronic_forms_client(admin_user)
    url = reverse("documents:form_document_rule_list")

    for i in range(4):
        f = _electronic_forms_make_form(tenant_a, admin_user, 300 + i)
        tpl = DocumentTemplate.objects.create(tenant=tenant_a, name=f"N1 Tpl {i}", content="<p>Body</p>", owner=admin_user)
        _electronic_forms_make_rule(tenant_a, f, name=f"N1 Rule {i}", template=tpl)
    q_n, sql_n = _electronic_forms_measure_queries(client, url)

    for i in range(4, 8):
        f = _electronic_forms_make_form(tenant_a, admin_user, 300 + i)
        tpl = DocumentTemplate.objects.create(tenant=tenant_a, name=f"N1 Tpl {i}", content="<p>Body</p>", owner=admin_user)
        _electronic_forms_make_rule(tenant_a, f, name=f"N1 Rule {i}", template=tpl)
    q_2n, sql_2n = _electronic_forms_measure_queries(client, url)

    assert q_2n - q_n == 0, f"form_document_rule_list N+1: N=4 -> {q_n}, 2N=8 -> {q_2n}\nExtra: {sql_2n[len(sql_n):]}"


def test_electronic_forms_n_plus_one_document_rule_detail(tenant_a, admin_user, electronic_forms_vendor_form, electronic_forms_doc_rule):
    client = _electronic_forms_client(admin_user)
    url = reverse("documents:form_document_rule_detail", args=[electronic_forms_doc_rule.pk])

    for i in range(4):
        u = _electronic_forms_make_member(tenant_a, f"rdet_n1_{i}")
        _electronic_forms_build_submission(
            tenant=tenant_a,
            form_obj=electronic_forms_vendor_form,
            status="submitted",
            response_data={"vendor_name": f"Vendor {i}", "contact_email": f"v{i}@example.com"},
            submitter_user=u,
            submitter_name="",
        )
    q_n, sql_n = _electronic_forms_measure_queries(client, url)

    for i in range(4, 8):
        u = _electronic_forms_make_member(tenant_a, f"rdet_n1_{i}")
        _electronic_forms_build_submission(
            tenant=tenant_a,
            form_obj=electronic_forms_vendor_form,
            status="submitted",
            response_data={"vendor_name": f"Vendor {i}", "contact_email": f"v{i}@example.com"},
            submitter_user=u,
            submitter_name="",
        )
    q_2n, sql_2n = _electronic_forms_measure_queries(client, url)

    assert q_2n - q_n == 0, f"form_document_rule_detail N+1: N=4 -> {q_n}, 2N=8 -> {q_2n}\nExtra: {sql_2n[len(sql_n):]}"


def test_electronic_forms_n_plus_one_workflow_step_list(tenant_a, admin_user):
    client = _electronic_forms_client(admin_user)
    url = reverse("documents:form_workflow_step_list")

    for i in range(4):
        f = _electronic_forms_make_form(tenant_a, admin_user, 400 + i)
        u = _electronic_forms_make_member(tenant_a, f"step_n1_{i}")
        _electronic_forms_make_step(tenant_a, f, order=10, name=f"N1 Step {i}", assignee_user=u)
    q_n, sql_n = _electronic_forms_measure_queries(client, url)

    for i in range(4, 8):
        f = _electronic_forms_make_form(tenant_a, admin_user, 400 + i)
        u = _electronic_forms_make_member(tenant_a, f"step_n1_{i}")
        _electronic_forms_make_step(tenant_a, f, order=10, name=f"N1 Step {i}", assignee_user=u)
    q_2n, sql_2n = _electronic_forms_measure_queries(client, url)

    assert q_2n - q_n == 0, f"form_workflow_step_list N+1: N=4 -> {q_n}, 2N=8 -> {q_2n}\nExtra: {sql_2n[len(sql_n):]}"


def test_electronic_forms_n_plus_one_form_create_notification_rules(tenant_a, admin_user):
    client = _electronic_forms_client(admin_user)
    url = reverse("documents:electronic_form_create")
    channel_kinds = ("email", "sms", "push", "in_app")

    for i in range(2):
        ch = NotificationChannel.objects.create(tenant=tenant_a, kind=channel_kinds[i], label=f"Channel {i}")
        NotificationRule.objects.create(
            tenant=tenant_a,
            name=f"EF N1 Rule {i}",
            event=f"ef.event.{i}",
            channel=ch,
            audience_kind="all",
        )
    q_n, sql_n = _electronic_forms_measure_queries(client, url)

    for i in range(2, 4):
        ch = NotificationChannel.objects.create(tenant=tenant_a, kind=channel_kinds[i], label=f"Channel {i}")
        NotificationRule.objects.create(
            tenant=tenant_a,
            name=f"EF N1 Rule {i}",
            event=f"ef.event.{i}",
            channel=ch,
            audience_kind="all",
        )
    q_2n, sql_2n = _electronic_forms_measure_queries(client, url)

    assert q_2n - q_n == 0, f"electronic_form_create N+1: N=2 -> {q_n}, 2N=4 -> {q_2n}\nExtra: {sql_2n[len(sql_n):]}"
