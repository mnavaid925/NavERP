"""View, filter, action, template, and query-invariance tests for 13.14 Archival & Long-Term Preservation."""
import hashlib
import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.documents.models.ApprovalWorkflow.DocumentApprovalWorkflows import DocumentApprovalWorkflow
from apps.documents.models.ArchivalPreservation.ArchivalPackages import ArchivalPackage
from apps.documents.models.ArchivalPreservation.ArchivePolicies import ArchivePolicy
from apps.documents.models.ArchivalPreservation.ArchiveRetrievalRequests import (
    ArchiveRetrievalRequest,
)
from apps.documents.models.ArchivalPreservation.FormatMigrationJobs import FormatMigrationJob
from apps.documents.models.AuditReporting.DocumentAuditTrails import DocumentAuditTrail
from apps.documents.models.RecordsManagement.DocumentLegalHolds import DocumentLegalHold
from apps.documents.models.RecordsManagement.RecordDeclarations import RecordDeclaration
from apps.documents.models.RecordsManagement.RetentionSchedules import RetentionSchedule
from apps.documents.models.StorageRepository.StorageVolumes import StorageVolume
from apps.documents.models.VersionControl.Documents import Document
from apps.documents.models.VersionControl.DocumentVersions import DocumentVersion

pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# Module-local helpers (prefixed with _archival_preservation_)
# ---------------------------------------------------------------------------


def _archival_preservation_assert_clean_html(html):
    assert "{#" not in html, "Template comment leak '{#' found in rendered HTML"
    assert "{% comment" not in html, "Template comment tag leak found in rendered HTML"
    assert "btn-icon btn-danger" not in html, "Deprecated 'btn-icon btn-danger' class found (I17)"


def _archival_preservation_assert_context_keys(response, expected_keys):
    assert response.context is not None, "Expected template response with context"
    missing = [key for key in expected_keys if key not in response.context]
    assert not missing, f"Missing contract context keys: {missing}"


def _archival_preservation_assert_sensitive_headers(response):
    cc = response.get("Cache-Control", "")
    assert "no-store" in cc and "private" in cc, f"Unexpected Cache-Control: {cc!r}"
    assert response.get("Pragma") == "no-cache"
    assert response.get("Referrer-Policy") == "no-referrer"
    assert response.get("X-Robots-Tag") == "noindex, nofollow"
    assert response.get("X-Content-Type-Options") == "nosniff"


def _archival_preservation_make_doc(tenant, owner, title="Archival Doc", **kwargs):
    defaults = {
        "document_type": "sop",
        "classification": "internal",
        "status": "published",
        "description": "Test archival document.",
    }
    defaults.update(kwargs)
    return Document.objects.create(tenant=tenant, owner=owner, title=title, **defaults)


def _archival_preservation_make_version(tenant, doc, author, label="1.0", **kwargs):
    defaults = {
        "major_number": 1,
        "minor_number": 0,
        "patch_number": 0,
        "version_type": "major",
        "status": "approved",
        "is_official": True,
        "extracted_text": "",
    }
    defaults.update(kwargs)
    return DocumentVersion.objects.create(
        tenant=tenant,
        document=doc,
        author=author,
        version_label=label,
        **defaults,
    )


def _archival_preservation_make_volume(tenant, code, name=None, tier="cold"):
    return StorageVolume.objects.create(
        tenant=tenant,
        name=name or f"Volume {code}",
        code=code,
        backend_type="local_filesystem",
        base_path=f"/var/storage/{code.lower()}",
        tier=tier,
        max_capacity_bytes=10 * 1024 * 1024 * 1024,
        utilized_bytes=0,
        is_default=False,
        is_active=True,
    )


def _archival_preservation_make_policy(tenant, owner, code, name=None, **kwargs):
    defaults = {
        "name": name or f"Policy {code}",
        "trigger_type": "age_modified",
        "age_threshold_days": 30,
        "target_document_type": "all",
        "min_classification": "public",
        "default_worm_mode": "governance",
        "default_worm_retention_years": 7,
        "cooldown_days": 120,
        "fixity_check_interval_days": 90,
        "is_active": True,
        "priority": 100,
    }
    defaults.update(kwargs)
    obj = ArchivePolicy(tenant=tenant, owner=owner, code=code, **defaults)
    obj.save()
    return obj


def _archival_preservation_make_package(tenant, owner, doc, version=None, **kwargs):
    defaults = {
        "title": f"Package for {doc.title}",
        "package_type": "aip",
        "package_format": "bagit",
        "oais_status": "preserved_aip",
        "preservation_format": "pdf_a_2b",
        "format_risk_level": "low",
        "checksum_algorithm": "sha256",
        "expected_checksum": "a" * 64,
        "fixity_status": "unverified",
        "worm_mode": "none",
        "vault_lock_state": "unlocked",
        "anchor_status": "not_anchored",
        "archive_size_bytes": 1024,
    }
    defaults.update(kwargs)
    obj = ArchivalPackage(
        tenant=tenant,
        archived_by=owner,
        document=doc,
        version=version,
        **defaults,
    )
    obj.save()
    return obj


def _archival_preservation_make_migration(tenant, owner, doc, source_version, **kwargs):
    defaults = {
        "migration_type": "pdf_a_conversion",
        "job_status": "queued",
        "source_format": "DOCX",
        "target_format": "pdf_a_2b",
        "conversion_engine": "manual_upload",
        "validation_status": "not_validated",
    }
    defaults.update(kwargs)
    obj = FormatMigrationJob(
        tenant=tenant,
        requested_by=owner,
        document=doc,
        source_version=source_version,
        **defaults,
    )
    obj.save()
    return obj


def _archival_preservation_make_retrieval(tenant, owner, pkg, **kwargs):
    defaults = {
        "title": f"Retrieval for {pkg.number}",
        "document": pkg.document,
        "request_type": "temporary_rehydration",
        "retrieval_tier": "standard",
        "status": "requested",
        "business_justification": "Routine archive retrieval verification.",
        "access_duration_hours": 72,
        "max_downloads": 5,
    }
    defaults.update(kwargs)
    obj = ArchiveRetrievalRequest(
        tenant=tenant,
        requested_by=owner,
        archival_package=pkg,
        **defaults,
    )
    obj.save()
    return obj


def _archival_preservation_make_legal_hold(tenant, doc, placed_by, matter_name="Hold Matter", matter_number="MAT-001"):
    return DocumentLegalHold.objects.create(
        tenant=tenant,
        document=doc,
        matter_name=matter_name,
        matter_number=matter_number,
        hold_reason="litigation",
        placed_by=placed_by,
        is_active=True,
    )


def _archival_preservation_read_streaming_body(response):
    assert response.streaming, "Expected StreamingHttpResponse"
    return b"".join(response.streaming_content).decode("utf-8")


# ---------------------------------------------------------------------------
# 1. CRUD routes + context keys + clean HTML + literal content (L3, L8, I17)
# ---------------------------------------------------------------------------


def test_archival_preservation_policy_crud_and_context(client_a, tenant_a, storage_volume, archival_preservation_policy):
    list_res = client_a.get(reverse("documents:archive_policy_list"))
    assert list_res.status_code == 200
    html = list_res.content.decode()
    _archival_preservation_assert_clean_html(html)
    assert archival_preservation_policy.number in html
    assert archival_preservation_policy.code in html
    _archival_preservation_assert_context_keys(
        list_res,
        [
            "policies", "page_obj", "total_count", "active_count",
            "age_trigger_count", "worm_compliance_count",
            "trigger_type_choices", "worm_mode_choices", "volumes",
            "q", "trigger_type", "worm_mode", "is_active", "volume",
        ],
    )

    create_get = client_a.get(reverse("documents:archive_policy_create"))
    assert create_get.status_code == 200
    _archival_preservation_assert_clean_html(create_get.content.decode())
    _archival_preservation_assert_context_keys(create_get, ["form", "is_edit"])
    assert create_get.context["is_edit"] is False

    create_post = client_a.post(
        reverse("documents:archive_policy_create"),
        data={
            "name": "Quarterly Compliance Policy",
            "code": "arch-qtr-01",
            "description": "Long-term compliance archival rule.",
            "trigger_type": "age_created",
            "age_threshold_days": 90,
            "target_document_type": "all",
            "min_classification": "internal",
            "target_volume": storage_volume.pk,
            "default_target_format": "pdf_a_2b",
            "default_package_format": "bagit",
            "default_worm_mode": "compliance",
            "default_worm_retention_years": 10,
            "auto_normalize_on_archive": "on",
            "default_rehydration_tier": "standard",
            "cooldown_days": 120,
            "fixity_check_interval_days": 90,
            "is_active": "on",
            "priority": 25,
            "notes": "Created via view test.",
        },
    )
    assert create_post.status_code == 302
    created = ArchivePolicy.objects.get(tenant=tenant_a, code="ARCH-QTR-01")
    assert create_post["Location"].endswith(reverse("documents:archive_policy_detail", args=[created.pk]))

    detail_res = client_a.get(reverse("documents:archive_policy_detail", args=[created.pk]))
    assert detail_res.status_code == 200
    detail_html = detail_res.content.decode()
    _archival_preservation_assert_clean_html(detail_html)
    assert created.number in detail_html
    assert "Quarterly Compliance Policy" in detail_html
    assert "escapejs" not in detail_html
    _archival_preservation_assert_context_keys(
        detail_res, ["policy", "packages", "migration_jobs", "eligible_preview_count"]
    )

    edit_get = client_a.get(reverse("documents:archive_policy_edit", args=[created.pk]))
    assert edit_get.status_code == 200
    _archival_preservation_assert_clean_html(edit_get.content.decode())
    _archival_preservation_assert_context_keys(edit_get, ["form", "policy", "is_edit"])
    assert edit_get.context["is_edit"] is True

    edit_post = client_a.post(
        reverse("documents:archive_policy_edit", args=[created.pk]),
        data={
            "name": "Quarterly Compliance Policy v2",
            "code": "ARCH-QTR-01",
            "description": "Updated description.",
            "trigger_type": "manual",
            "target_document_type": "all",
            "min_classification": "confidential",
            "target_volume": storage_volume.pk,
            "default_target_format": "pdf_a_3b",
            "default_package_format": "mets_premis",
            "default_worm_mode": "governance",
            "default_worm_retention_years": 5,
            "default_rehydration_tier": "expedited",
            "cooldown_days": 60,
            "fixity_check_interval_days": 30,
            "is_active": "on",
            "priority": 15,
            "notes": "",
        },
    )
    assert edit_post.status_code == 302
    created.refresh_from_db()
    assert created.name == "Quarterly Compliance Policy v2"
    assert created.trigger_type == "manual"

    delete_post = client_a.post(reverse("documents:archive_policy_delete", args=[created.pk]))
    assert delete_post.status_code == 302
    assert not ArchivePolicy.objects.filter(pk=created.pk).exists()


@pytest.mark.parametrize(
    "package_type,expected_oais_status",
    [
        ("dip", "disseminated_dip"),
        ("sip", "ingesting_sip"),
        ("aip", "validating"),
    ],
)
def test_archival_preservation_package_create_initial_oais_status(
    client_a, tenant_a, document, document_version, storage_volume, archival_preservation_policy,
    package_type, expected_oais_status,
):
    res = client_a.post(
        reverse("documents:archival_package_create"),
        data={
            "title": f"Created {package_type.upper()} Package",
            "document": document.pk,
            "version": document_version.pk,
            "policy": archival_preservation_policy.pk,
            "storage_volume": storage_volume.pk,
            "package_type": package_type,
            "package_format": "bagit",
            "storage_location": f"cold/{package_type}/unit",
            "archive_size_bytes": 512,
            "detected_mime_type": "application/pdf",
            "pronom_puid": "fmt/477",
            "preservation_format": "pdf_a_2b",
            "format_risk_level": "low",
            "checksum_algorithm": "sha256",
            "expected_checksum": "c" * 64,
            "worm_mode": "none",
            "notes": "",
        },
    )
    assert res.status_code == 302
    pkg = ArchivalPackage.objects.get(tenant=tenant_a, title=f"Created {package_type.upper()} Package")
    assert pkg.oais_status == expected_oais_status
    assert pkg.archived_at is None


def test_archival_preservation_package_crud_and_context(
    client_a, tenant_a, document, document_version, storage_volume,
    archival_preservation_policy, archival_preservation_package,
):
    list_res = client_a.get(reverse("documents:archival_package_list"))
    assert list_res.status_code == 200
    list_html = list_res.content.decode()
    _archival_preservation_assert_clean_html(list_html)
    assert archival_preservation_package.number in list_html
    assert archival_preservation_package.title in list_html
    _archival_preservation_assert_context_keys(
        list_res,
        [
            "packages", "page_obj", "total_count", "preserved_count",
            "worm_locked_count", "fixity_mismatch_count", "obsolete_risk_count",
            "oais_status_choices", "fixity_status_choices", "worm_mode_choices",
            "format_risk_choices", "package_type_choices", "volumes", "policies",
            "q", "oais_status", "fixity_status", "worm_mode", "format_risk",
            "package_type", "volume", "policy",
        ],
    )

    create_get = client_a.get(reverse("documents:archival_package_create"))
    assert create_get.status_code == 200
    _archival_preservation_assert_clean_html(create_get.content.decode())
    _archival_preservation_assert_context_keys(create_get, ["form", "is_edit"])

    create_post = client_a.post(
        reverse("documents:archival_package_create"),
        data={
            "title": "CRUD Smoke AIP Package",
            "document": document.pk,
            "version": document_version.pk,
            "policy": archival_preservation_policy.pk,
            "storage_volume": storage_volume.pk,
            "package_type": "aip",
            "package_format": "bagit",
            "storage_location": "cold/crud/aip",
            "archive_size_bytes": 4096,
            "preservation_format": "pdf_a_2b",
            "format_risk_level": "low",
            "checksum_algorithm": "sha256",
            "expected_checksum": "d" * 64,
            "worm_mode": "none",
            "notes": "",
        },
    )
    assert create_post.status_code == 302
    pkg = ArchivalPackage.objects.get(tenant=tenant_a, title="CRUD Smoke AIP Package")

    detail_res = client_a.get(reverse("documents:archival_package_detail", args=[pkg.pk]))
    assert detail_res.status_code == 200
    detail_html = detail_res.content.decode()
    _archival_preservation_assert_clean_html(detail_html)
    assert pkg.number in detail_html
    assert "CRUD Smoke AIP Package" in detail_html
    _archival_preservation_assert_context_keys(
        detail_res,
        [
            "package", "migration_jobs", "retrieval_requests", "active_legal_holds",
            "can_advance_vault_lock", "can_delete", "can_anchor",
            "bag_manifest_pretty", "premis_agents_pretty", "premis_rights_pretty",
            "anchor_method_choices",
        ],
    )

    edit_get = client_a.get(reverse("documents:archival_package_edit", args=[pkg.pk]))
    assert edit_get.status_code == 200
    _archival_preservation_assert_clean_html(edit_get.content.decode())
    _archival_preservation_assert_context_keys(edit_get, ["form", "package", "is_edit"])

    edit_post = client_a.post(
        reverse("documents:archival_package_edit", args=[pkg.pk]),
        data={
            "title": "CRUD Smoke AIP Updated",
            "document": document.pk,
            "version": document_version.pk,
            "policy": archival_preservation_policy.pk,
            "storage_volume": storage_volume.pk,
            "package_type": "aip",
            "package_format": "mets_premis",
            "storage_location": "cold/crud/aip-v2",
            "archive_size_bytes": 8192,
            "preservation_format": "pdf_a_3b",
            "format_risk_level": "moderate",
            "checksum_algorithm": "sha256",
            "expected_checksum": "d" * 64,
            "worm_mode": "none",
            "notes": "Updated notes.",
        },
    )
    assert edit_post.status_code == 302
    pkg.refresh_from_db()
    assert pkg.title == "CRUD Smoke AIP Updated"
    assert pkg.format_risk_level == "moderate"

    delete_post = client_a.post(reverse("documents:archival_package_delete", args=[pkg.pk]))
    assert delete_post.status_code == 302
    assert not ArchivalPackage.objects.filter(pk=pkg.pk).exists()


def test_archival_preservation_migration_job_crud_and_context(
    client_a, tenant_a, document, document_version,
    archival_preservation_package, archival_preservation_policy, archival_preservation_migration_job,
):
    list_res = client_a.get(reverse("documents:format_migration_job_list"))
    assert list_res.status_code == 200
    list_html = list_res.content.decode()
    _archival_preservation_assert_clean_html(list_html)
    assert archival_preservation_migration_job.number in list_html
    _archival_preservation_assert_context_keys(
        list_res,
        [
            "jobs", "page_obj", "total_count", "queued_count",
            "completed_count", "validation_failed_count", "warning_count",
            "job_status_choices", "migration_type_choices",
            "validation_status_choices", "target_format_choices",
            "q", "job_status", "migration_type", "validation_status",
            "target_format", "is_admin",
        ],
    )

    create_get = client_a.get(reverse("documents:format_migration_job_create"))
    assert create_get.status_code == 200
    _archival_preservation_assert_clean_html(create_get.content.decode())
    _archival_preservation_assert_context_keys(create_get, ["form", "is_edit"])

    create_post = client_a.post(
        reverse("documents:format_migration_job_create"),
        data={
            "document": document.pk,
            "source_version": document_version.pk,
            "archival_package": archival_preservation_package.pk,
            "policy": archival_preservation_policy.pk,
            "migration_type": "normalization_ingest",
            "source_format": "DOC",
            "source_pronom_puid": "fmt/40",
            "target_format": "pdf_a_2b",
            "target_pronom_puid": "fmt/477",
            "keep_original_bitstream": "on",
            "conversion_engine": "libreoffice_headless",
            "engine_version": "7.6",
            "validation_status": "not_validated",
            "validation_profile": "PDF/A-2b",
            "validation_report_json": json.dumps({"checks": 12, "errors": 0}),
            "notes": "CRUD migration job.",
        },
    )
    assert create_post.status_code == 302
    job = FormatMigrationJob.objects.get(tenant=tenant_a, source_pronom_puid="fmt/40")

    detail_res = client_a.get(reverse("documents:format_migration_job_detail", args=[job.pk]))
    assert detail_res.status_code == 200
    detail_html = detail_res.content.decode()
    _archival_preservation_assert_clean_html(detail_html)
    assert job.number in detail_html
    _archival_preservation_assert_context_keys(
        detail_res,
        [
            "job", "can_complete", "can_cancel", "can_edit_delete",
            "validation_status_choices", "validation_report_pretty",
        ],
    )

    edit_get = client_a.get(reverse("documents:format_migration_job_edit", args=[job.pk]))
    assert edit_get.status_code == 200
    _archival_preservation_assert_clean_html(edit_get.content.decode())
    _archival_preservation_assert_context_keys(edit_get, ["form", "job", "is_edit"])

    edit_post = client_a.post(
        reverse("documents:format_migration_job_edit", args=[job.pk]),
        data={
            "document": document.pk,
            "source_version": document_version.pk,
            "archival_package": archival_preservation_package.pk,
            "policy": archival_preservation_policy.pk,
            "migration_type": "obsolescence_migration",
            "source_format": "DOC",
            "source_pronom_puid": "fmt/40",
            "target_format": "pdf_a_3b",
            "target_pronom_puid": "fmt/480",
            "keep_original_bitstream": "on",
            "conversion_engine": "ghostscript",
            "engine_version": "10.02",
            "validation_status": "not_validated",
            "validation_profile": "PDF/A-3b",
            "validation_report_json": json.dumps({"checks": 14, "errors": 0}),
            "notes": "Updated migration job.",
        },
    )
    assert edit_post.status_code == 302
    job.refresh_from_db()
    assert job.target_format == "pdf_a_3b"
    assert job.migration_type == "obsolescence_migration"

    delete_post = client_a.post(reverse("documents:format_migration_job_delete", args=[job.pk]))
    assert delete_post.status_code == 302
    assert not FormatMigrationJob.objects.filter(pk=job.pk).exists()


def test_archival_preservation_retrieval_request_crud_and_context(
    client_a, tenant_a, document, archival_preservation_package, archival_preservation_retrieval_request,
):
    list_res = client_a.get(reverse("documents:archive_retrieval_request_list"))
    assert list_res.status_code == 200
    list_html = list_res.content.decode()
    _archival_preservation_assert_clean_html(list_html)
    assert archival_preservation_retrieval_request.number in list_html
    assert archival_preservation_retrieval_request.title in list_html
    _archival_preservation_assert_context_keys(
        list_res,
        [
            "requests_list", "page_obj", "total_count", "pending_count",
            "ready_count", "active_grants_count", "overdue_rearchive_count",
            "status_choices", "request_type_choices", "retrieval_tier_choices",
            "q", "status", "request_type", "retrieval_tier", "is_admin",
        ],
    )

    create_get = client_a.get(reverse("documents:archive_retrieval_request_create"))
    assert create_get.status_code == 200
    _archival_preservation_assert_clean_html(create_get.content.decode())
    _archival_preservation_assert_context_keys(create_get, ["form", "is_edit"])

    create_post = client_a.post(
        reverse("documents:archive_retrieval_request_create"),
        data={
            "title": "CRUD Rehydration Request",
            "archival_package": archival_preservation_package.pk,
            "document": document.pk,
            "request_type": "temporary_rehydration",
            "retrieval_tier": "expedited",
            "estimated_sla_hours": "4.50",
            "business_justification": "Regulatory audit retrieval.",
            "access_duration_hours": 48,
            "recipient_name": "Auditor Alice",
            "recipient_email": "alice@example.com",
            "allow_download": "on",
            "max_downloads": 3,
            "notes": "",
        },
    )
    assert create_post.status_code == 302
    req = ArchiveRetrievalRequest.objects.get(tenant=tenant_a, title="CRUD Rehydration Request")
    assert req.legal_hold_checked is False

    detail_res = client_a.get(reverse("documents:archive_retrieval_request_detail", args=[req.pk]))
    assert detail_res.status_code == 200
    detail_html = detail_res.content.decode()
    _archival_preservation_assert_clean_html(detail_html)
    assert req.number in detail_html
    assert "CRUD Rehydration Request" in detail_html
    _archival_preservation_assert_context_keys(
        detail_res,
        ["req", "grant_form", "grant_reveal", "active_legal_holds", "now", "can_edit_delete"],
    )

    edit_get = client_a.get(reverse("documents:archive_retrieval_request_edit", args=[req.pk]))
    assert edit_get.status_code == 200
    _archival_preservation_assert_clean_html(edit_get.content.decode())
    _archival_preservation_assert_context_keys(edit_get, ["form", "req", "is_edit"])

    edit_post = client_a.post(
        reverse("documents:archive_retrieval_request_edit", args=[req.pk]),
        data={
            "title": "CRUD Rehydration Request Updated",
            "archival_package": archival_preservation_package.pk,
            "document": document.pk,
            "request_type": "dip_export",
            "retrieval_tier": "high_priority",
            "estimated_sla_hours": "2.00",
            "business_justification": "Updated audit retrieval.",
            "access_duration_hours": 24,
            "recipient_name": "Auditor Bob",
            "recipient_email": "bob@example.com",
            "max_downloads": 2,
            "notes": "Edited.",
        },
    )
    assert edit_post.status_code == 302
    req.refresh_from_db()
    assert req.title == "CRUD Rehydration Request Updated"
    assert req.request_type == "dip_export"

    delete_post = client_a.post(reverse("documents:archive_retrieval_request_delete", args=[req.pk]))
    assert delete_post.status_code == 302
    assert not ArchiveRetrievalRequest.objects.filter(pk=req.pk).exists()


def test_archival_preservation_confirm_escapejs_on_special_title(
    client_a, tenant_a, admin_user, document, archival_preservation_package,
):
    from django.utils.html import escapejs

    # Ensure delete confirmations escape JS characters cleanly (M9).
    pkg = _archival_preservation_make_package(
        tenant_a, admin_user, document, title="Package 'Quoted' \"Item\""
    )
    res = client_a.get(reverse("documents:archival_package_detail", args=[pkg.pk]))
    assert res.status_code == 200
    html = res.content.decode()
    assert f"Delete archival package {escapejs(pkg.number)}?" in html
    assert 'onsubmit="return confirm(' in html
    # Also verify escapejs is applied to list view delete confirmation and vault lock confirmation.
    list_res = client_a.get(reverse("documents:archival_package_list"))
    assert list_res.status_code == 200
    assert escapejs(pkg.number) in list_res.content.decode()


# ---------------------------------------------------------------------------
# 2. Filters (every closed-vocab value exact match per L44 + junk params L11)
# ---------------------------------------------------------------------------


def test_archival_preservation_policy_list_filters_and_junk_params(client_a, tenant_a, admin_user):
    vol1 = _archival_preservation_make_volume(tenant_a, "VOL-PF1", "Alpha Vault")
    vol2 = _archival_preservation_make_volume(tenant_a, "VOL-PF2", "Beta Vault")
    trigger_map = {}
    for idx, (trig, _) in enumerate(ArchivePolicy.TRIGGER_TYPE_CHOICES):
        worm = [c[0] for c in ArchivePolicy.WORM_MODE_CHOICES][idx % len(ArchivePolicy.WORM_MODE_CHOICES)]
        pol = _archival_preservation_make_policy(
            tenant_a,
            admin_user,
            f"POLF-{idx}",
            name=f"PolicyTrig {trig}",
            trigger_type=trig,
            age_threshold_days=30 if trig.startswith("age_") else None,
            default_worm_mode=worm,
            default_worm_retention_years=5 if worm != "none" else 0,
            is_active=(idx % 2 == 0),
            target_volume=vol1 if idx == 0 else vol2,
        )
        trigger_map[trig] = pol

    url = reverse("documents:archive_policy_list")
    for trig, expected in trigger_map.items():
        res = client_a.get(url, {"trigger_type": trig})
        assert res.status_code == 200
        assert [p.pk for p in res.context["policies"]] == [expected.pk]

    for worm, _ in ArchivePolicy.WORM_MODE_CHOICES:
        expected_ids = set(
            ArchivePolicy.objects.filter(tenant=tenant_a, default_worm_mode=worm).values_list("pk", flat=True)
        )
        res = client_a.get(url, {"worm_mode": worm})
        assert res.status_code == 200
        assert {p.pk for p in res.context["policies"]} == expected_ids

    res_active = client_a.get(url, {"is_active": "active"})
    assert {p.pk for p in res_active.context["policies"]} == set(
        ArchivePolicy.objects.filter(tenant=tenant_a, is_active=True).values_list("pk", flat=True)
    )
    res_inactive = client_a.get(url, {"is_active": "inactive"})
    assert {p.pk for p in res_inactive.context["policies"]} == set(
        ArchivePolicy.objects.filter(tenant=tenant_a, is_active=False).values_list("pk", flat=True)
    )
    res_vol = client_a.get(url, {"volume": str(vol1.pk)})
    assert [p.pk for p in res_vol.context["policies"]] == [trigger_map["age_created"].pk]

    res_q = client_a.get(url, {"q": "POLF-0"})
    assert [p.pk for p in res_q.context["policies"]] == [trigger_map["age_created"].pk]

    # Junk params must return 200 and ignore invalid choices / non-numeric FKs (L11).
    junk = client_a.get(
        url,
        {"trigger_type": "not_valid", "worm_mode": "invalid", "is_active": "maybe", "volume": "abc"},
    )
    assert junk.status_code == 200
    assert junk.context["total_count"] == len(trigger_map)
    assert client_a.get(url, {"volume": "999999"}).status_code == 200


def test_archival_preservation_package_list_filters_and_junk_params(client_a, tenant_a, admin_user):
    doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Filter Target Doc")
    vol1 = _archival_preservation_make_volume(tenant_a, "VOL-PKF1")
    pol1 = _archival_preservation_make_policy(tenant_a, admin_user, "POL-PKF1", trigger_type="manual", age_threshold_days=None)

    oais_map = {}
    for idx, (oais, _) in enumerate(ArchivalPackage.OAIS_STATUS_CHOICES):
        pkg = _archival_preservation_make_package(
            tenant_a,
            admin_user,
            doc,
            title=f"Pkg OAIS {oais}",
            oais_status=oais,
            fixity_status=ArchivalPackage.FIXITY_STATUS_CHOICES[idx % len(ArchivalPackage.FIXITY_STATUS_CHOICES)][0],
            worm_mode=ArchivalPackage.WORM_MODE_CHOICES[idx % len(ArchivalPackage.WORM_MODE_CHOICES)][0],
            format_risk_level=ArchivalPackage.FORMAT_RISK_CHOICES[idx % len(ArchivalPackage.FORMAT_RISK_CHOICES)][0],
            package_type=ArchivalPackage.PACKAGE_TYPE_CHOICES[idx % len(ArchivalPackage.PACKAGE_TYPE_CHOICES)][0],
            storage_volume=vol1 if idx == 0 else None,
            policy=pol1 if idx == 1 else None,
            pronom_puid=f"fmt/{900 + idx}",
        )
        oais_map[oais] = pkg

    url = reverse("documents:archival_package_list")
    for oais, expected in oais_map.items():
        res = client_a.get(url, {"oais_status": oais})
        assert res.status_code == 200
        assert [p.pk for p in res.context["packages"]] == [expected.pk]

    for field_param, model_field, choices in [
        ("fixity_status", "fixity_status", ArchivalPackage.FIXITY_STATUS_CHOICES),
        ("worm_mode", "worm_mode", ArchivalPackage.WORM_MODE_CHOICES),
        ("format_risk", "format_risk_level", ArchivalPackage.FORMAT_RISK_CHOICES),
        ("package_type", "package_type", ArchivalPackage.PACKAGE_TYPE_CHOICES),
    ]:
        for val, _ in choices:
            expected_ids = set(
                ArchivalPackage.objects.filter(tenant=tenant_a, **{model_field: val}).values_list("pk", flat=True)
            )
            res = client_a.get(url, {field_param: val})
            assert res.status_code == 200
            assert {p.pk for p in res.context["packages"]} == expected_ids

    assert [p.pk for p in client_a.get(url, {"volume": str(vol1.pk)}).context["packages"]] == [oais_map["ingesting_sip"].pk]
    assert [p.pk for p in client_a.get(url, {"policy": str(pol1.pk)}).context["packages"]] == [oais_map["validating"].pk]
    assert [p.pk for p in client_a.get(url, {"q": "fmt/900"}).context["packages"]] == [oais_map["ingesting_sip"].pk]

    junk = client_a.get(
        url,
        {
            "oais_status": "bogus", "fixity_status": "bogus", "worm_mode": "bogus",
            "format_risk": "bogus", "package_type": "bogus", "volume": "xyz", "policy": "-5",
        },
    )
    assert junk.status_code == 200
    assert junk.context["total_count"] == len(oais_map)


def test_archival_preservation_migration_list_filters_and_junk_params(client_a, tenant_a, admin_user):
    doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Mig Filter Doc")
    ver = _archival_preservation_make_version(tenant_a, doc, admin_user)
    target_choices = FormatMigrationJob.TARGET_FORMAT_CHOICES
    status_choices = FormatMigrationJob.JOB_STATUS_CHOICES
    mtype_choices = FormatMigrationJob.MIGRATION_TYPE_CHOICES
    val_choices = FormatMigrationJob.VALIDATION_STATUS_CHOICES

    total = len(target_choices)
    for idx in range(total):
        _archival_preservation_make_migration(
            tenant_a,
            admin_user,
            doc,
            ver,
            job_status=status_choices[idx % len(status_choices)][0],
            migration_type=mtype_choices[idx % len(mtype_choices)][0],
            validation_status=val_choices[idx % len(val_choices)][0],
            target_format=target_choices[idx][0],
            source_pronom_puid=f"x-fmt/{100 + idx}",
        )

    url = reverse("documents:format_migration_job_list")
    for param, choices in [
        ("job_status", status_choices),
        ("migration_type", mtype_choices),
        ("validation_status", val_choices),
        ("target_format", target_choices),
    ]:
        for val, _ in choices:
            expected_ids = set(
                FormatMigrationJob.objects.filter(tenant=tenant_a, **{param: val}).values_list("pk", flat=True)
            )
            res = client_a.get(url, {param: val})
            assert res.status_code == 200
            assert {j.pk for j in res.context["jobs"]} == expected_ids

    res_q = client_a.get(url, {"q": "x-fmt/100"})
    assert res_q.status_code == 200
    assert res_q.context["total_count"] == 1

    junk = client_a.get(
        url,
        {"job_status": "bogus", "migration_type": "bogus", "validation_status": "bogus", "target_format": "bogus"},
    )
    assert junk.status_code == 200
    assert junk.context["total_count"] == total


def test_archival_preservation_retrieval_list_filters_and_junk_params(client_a, tenant_a, admin_user):
    doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Ret Filter Doc")
    pkg = _archival_preservation_make_package(tenant_a, admin_user, doc)
    status_choices = ArchiveRetrievalRequest.STATUS_CHOICES
    rtype_choices = ArchiveRetrievalRequest.REQUEST_TYPE_CHOICES
    tier_choices = ArchiveRetrievalRequest.RETRIEVAL_TIER_CHOICES

    for idx, (st, _) in enumerate(status_choices):
        _archival_preservation_make_retrieval(
            tenant_a,
            admin_user,
            pkg,
            title=f"Ret Filter {st}",
            status=st,
            request_type=rtype_choices[idx % len(rtype_choices)][0],
            retrieval_tier=tier_choices[idx % len(tier_choices)][0],
            recipient_email=f"r{idx}@example.com",
        )

    url = reverse("documents:archive_retrieval_request_list")
    for param, choices in [
        ("status", status_choices),
        ("request_type", rtype_choices),
        ("retrieval_tier", tier_choices),
    ]:
        for val, _ in choices:
            expected_ids = set(
                ArchiveRetrievalRequest.objects.filter(tenant=tenant_a, **{param: val}).values_list("pk", flat=True)
            )
            res = client_a.get(url, {param: val})
            assert res.status_code == 200
            assert {r.pk for r in res.context["requests_list"]} == expected_ids

    res_q = client_a.get(url, {"q": "r0@example.com"})
    assert res_q.status_code == 200
    assert res_q.context["total_count"] == 1

    junk = client_a.get(url, {"status": "bogus", "request_type": "bogus", "retrieval_tier": "bogus"})
    assert junk.status_code == 200
    assert junk.context["total_count"] == len(status_choices)


def test_archival_preservation_worm_vault_and_search_filters(client_a, tenant_a, admin_user):
    doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Quantum Ledger", tags="sox-2026")
    ver = _archival_preservation_make_version(
        tenant_a, doc, admin_user, extracted_text="Contains unique needlephrase XZ99 preserved text."
    )
    vol = _archival_preservation_make_volume(tenant_a, "VOL-WS1")
    pol = _archival_preservation_make_policy(tenant_a, admin_user, "POL-WS1", trigger_type="manual", age_threshold_days=None)

    for idx, (anc, _) in enumerate(ArchivalPackage.ANCHOR_STATUS_CHOICES):
        lock_state = ArchivalPackage.VAULT_LOCK_STATE_CHOICES[idx % len(ArchivalPackage.VAULT_LOCK_STATE_CHOICES)][0]
        worm = ArchivalPackage.WORM_MODE_CHOICES[idx % len(ArchivalPackage.WORM_MODE_CHOICES)][0]
        oais = ArchivalPackage.OAIS_STATUS_CHOICES[idx % len(ArchivalPackage.OAIS_STATUS_CHOICES)][0]
        risk = ArchivalPackage.FORMAT_RISK_CHOICES[idx % len(ArchivalPackage.FORMAT_RISK_CHOICES)][0]
        fixity = ArchivalPackage.FIXITY_STATUS_CHOICES[idx % len(ArchivalPackage.FIXITY_STATUS_CHOICES)][0]
        _archival_preservation_make_package(
            tenant_a,
            admin_user,
            doc,
            version=ver if idx == 0 else None,
            title=f"VaultPkg {idx}",
            vault_lock_state=lock_state,
            worm_mode=worm,
            anchor_status=anc,
            oais_status=oais,
            format_risk_level=risk,
            fixity_status=fixity,
            storage_volume=vol if idx == 0 else None,
            policy=pol if idx == 0 else None,
            pronom_puid=f"fmt/{500 + idx}",
        )

    vault_url = reverse("documents:archival_worm_vault")
    for param, choices in [
        ("vault_lock_state", ArchivalPackage.VAULT_LOCK_STATE_CHOICES),
        ("worm_mode", ArchivalPackage.WORM_MODE_CHOICES),
        ("anchor_status", ArchivalPackage.ANCHOR_STATUS_CHOICES),
    ]:
        for val, _ in choices:
            expected = set(ArchivalPackage.objects.filter(tenant=tenant_a, **{param: val}).values_list("pk", flat=True))
            res = client_a.get(vault_url, {param: val})
            assert res.status_code == 200
            _archival_preservation_assert_clean_html(res.content.decode())
            assert {p.pk for p in res.context["packages"]} == expected
    vault_base = client_a.get(vault_url)
    _archival_preservation_assert_context_keys(
        vault_base,
        [
            "packages", "page_obj", "total_count", "compliance_locked_count",
            "lock_in_progress_count", "governance_count", "anchored_count",
            "legal_hold_count", "vault_lock_state_choices", "worm_mode_choices",
            "anchor_status_choices", "q", "vault_lock_state", "worm_mode", "anchor_status",
        ],
    )
    assert client_a.get(vault_url, {"vault_lock_state": "bad", "worm_mode": "bad", "anchor_status": "bad"}).status_code == 200

    search_url = reverse("documents:archival_search")
    search_base = client_a.get(search_url)
    assert search_base.status_code == 200
    _archival_preservation_assert_clean_html(search_base.content.decode())
    _archival_preservation_assert_context_keys(
        search_base,
        [
            "packages", "page_obj", "total_results", "volumes", "policies",
            "oais_status_choices", "format_risk_choices", "worm_mode_choices",
            "fixity_status_choices", "q", "volume", "policy", "oais_status",
            "format_risk", "worm_mode", "fixity_status", "pronom_puid",
        ],
    )

    # I16: 1-char query must NOT trigger extracted_text match; 2+ char MUST match.
    # 'Z' does not appear in document title/number/tags/puid/mime — only in extracted_text.
    res_1char = client_a.get(search_url, {"q": "Z"})
    assert res_1char.status_code == 200
    assert res_1char.context["total_results"] == 0

    res_2char = client_a.get(search_url, {"q": "XZ99"})
    assert res_2char.status_code == 200
    assert res_2char.context["total_results"] == 1

    # I16: 200-char query is truncated to 120 chars.
    long_q = "A" * 200
    res_long = client_a.get(search_url, {"q": long_q})
    assert res_long.status_code == 200
    assert len(res_long.context["q"]) == 120

    res_puid = client_a.get(search_url, {"pronom_puid": "fmt/500"})
    assert res_puid.context["total_results"] == 1
    assert client_a.get(search_url, {"volume": str(vol.pk)}).context["total_results"] == 1
    assert client_a.get(search_url, {"policy": str(pol.pk)}).context["total_results"] == 1
    assert client_a.get(search_url, {"volume": "junk", "policy": "junk", "oais_status": "junk"}).status_code == 200


# ---------------------------------------------------------------------------
# 3. Pagination (?page=2 and ?page=999 per L9)
# ---------------------------------------------------------------------------


def test_archival_preservation_pagination_across_all_lists(client_a, tenant_a, admin_user):
    doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Paginated Doc")
    ver = _archival_preservation_make_version(tenant_a, doc, admin_user)
    for i in range(17):
        _archival_preservation_make_policy(
            tenant_a, admin_user, f"PGPOL-{i:02d}", trigger_type="manual", age_threshold_days=None, priority=i
        )
        pkg = _archival_preservation_make_package(tenant_a, admin_user, doc, version=ver, title=f"PGPKG-{i:02d}")
        _archival_preservation_make_migration(tenant_a, admin_user, doc, ver)
        _archival_preservation_make_retrieval(tenant_a, admin_user, pkg, title=f"PGRET-{i:02d}")

    for url_name, ctx_list_key in [
        ("documents:archive_policy_list", "policies"),
        ("documents:archival_package_list", "packages"),
        ("documents:format_migration_job_list", "jobs"),
        ("documents:archive_retrieval_request_list", "requests_list"),
        ("documents:archival_worm_vault", "packages"),
        ("documents:archival_search", "packages"),
    ]:
        url = reverse(url_name)
        res_p2 = client_a.get(url, {"page": 2})
        assert res_p2.status_code == 200, f"{url_name} ?page=2 failed"
        assert res_p2.context["page_obj"].number == 2
        assert len(res_p2.context[ctx_list_key]) == 2

        res_p999 = client_a.get(url, {"page": 999})
        assert res_p999.status_code == 200, f"{url_name} ?page=999 failed"
        assert res_p999.context["page_obj"].number == 2


# ---------------------------------------------------------------------------
# 4. Empty-tenant state & archival_dashboard NULL-honesty
# ---------------------------------------------------------------------------


def test_archival_preservation_empty_tenant_states_and_dashboard_null_honesty(client_b):
    for url_name in [
        "documents:archive_policy_list",
        "documents:archival_package_list",
        "documents:format_migration_job_list",
        "documents:archive_retrieval_request_list",
        "documents:archival_worm_vault",
        "documents:archival_search",
    ]:
        res = client_b.get(reverse(url_name))
        assert res.status_code == 200, f"Empty state failed on {url_name}"
        _archival_preservation_assert_clean_html(res.content.decode())

    dash = client_b.get(reverse("documents:archival_dashboard"))
    assert dash.status_code == 200
    _archival_preservation_assert_clean_html(dash.content.decode())
    _archival_preservation_assert_context_keys(
        dash,
        [
            "total_packages", "preserved_count", "total_size_display",
            "sized_package_count", "unsized_package_count",
            "fixity_valid_count", "fixity_mismatch_count", "fixity_unverified_count",
            "worm_locked_count", "compliance_locked_count", "anchored_count",
            "high_risk_count", "obsolete_count", "open_migrations_count",
            "failed_migrations_count", "open_retrievals_count", "active_grants_count",
            "risk_breakdown", "oais_breakdown", "recent_packages", "recent_retrievals",
        ],
    )
    assert dash.context["total_packages"] == 0
    assert dash.context["total_size_display"] == "—"
    assert dash.context["sized_package_count"] == 0
    assert dash.context["unsized_package_count"] == 0


def test_archival_preservation_dashboard_unsized_and_breakdown_counts(client_a, tenant_a, admin_user):
    doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Dash Doc")
    ver = _archival_preservation_make_version(tenant_a, doc, admin_user)
    unsized = _archival_preservation_make_package(
        tenant_a, admin_user, doc, version=ver, archive_size_bytes=None, format_risk_level="obsolete", oais_status="preserved_aip"
    )
    dash_unsized = client_a.get(reverse("documents:archival_dashboard"))
    assert dash_unsized.status_code == 200
    assert dash_unsized.context["total_size_display"] == "—"
    assert dash_unsized.context["unsized_package_count"] == 1
    assert dash_unsized.context["sized_package_count"] == 0

    _archival_preservation_make_package(
        tenant_a, admin_user, doc, version=ver, archive_size_bytes=2048,
        format_risk_level="high", oais_status="validating", fixity_status="valid",
        anchor_status="anchored", is_worm_locked=True, worm_mode="compliance",
        vault_lock_state="locked_immutable",
    )
    _archival_preservation_make_migration(tenant_a, admin_user, doc, ver, job_status="queued")
    _archival_preservation_make_migration(tenant_a, admin_user, doc, ver, job_status="failed", validation_status="failed")
    _archival_preservation_make_retrieval(tenant_a, admin_user, unsized, status="requested")

    dash = client_a.get(reverse("documents:archival_dashboard"))
    assert dash.status_code == 200
    assert dash.context["total_packages"] == 2
    assert dash.context["preserved_count"] == 1
    assert dash.context["total_size_display"] == "2.0 KB"
    assert dash.context["sized_package_count"] == 1
    assert dash.context["unsized_package_count"] == 1
    assert dash.context["fixity_valid_count"] == 1
    assert dash.context["worm_locked_count"] == 1
    assert dash.context["compliance_locked_count"] == 1
    assert dash.context["anchored_count"] == 1
    assert dash.context["high_risk_count"] == 1
    assert dash.context["obsolete_count"] == 1
    assert dash.context["open_migrations_count"] == 1
    assert dash.context["failed_migrations_count"] == 1
    assert dash.context["open_retrievals_count"] == 1

    risk_map = {row["key"]: row["count"] for row in dash.context["risk_breakdown"]}
    assert risk_map["obsolete"] == 1 and risk_map["high"] == 1
    oais_map = {row["key"]: row["count"] for row in dash.context["oais_breakdown"]}
    assert oais_map["preserved_aip"] == 1 and oais_map["validating"] == 1


# ---------------------------------------------------------------------------
# 5. Dedicated actions: archive_policy_preview
# ---------------------------------------------------------------------------


def test_archival_preservation_policy_preview_triggers_and_inactive_banner(client_a, tenant_a, admin_user):
    old_doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Old Eligible Doc")
    new_doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Fresh Recent Doc")
    archived_doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Already Archived Doc", status="archived")
    Document.objects.filter(pk=old_doc.pk).update(updated_at=timezone.now() - timedelta(days=90))
    Document.objects.filter(pk=archived_doc.pk).update(updated_at=timezone.now() - timedelta(days=90))
    _archival_preservation_make_legal_hold(tenant_a, old_doc, admin_user, matter_name="Preview Hold")

    manual_pol = _archival_preservation_make_policy(
        tenant_a, admin_user, "PREV-MAN", trigger_type="manual", age_threshold_days=None, is_active=False
    )
    res_manual = client_a.get(reverse("documents:archive_policy_preview", args=[manual_pol.pk]))
    assert res_manual.status_code == 200
    manual_html = res_manual.content.decode()
    _archival_preservation_assert_clean_html(manual_html)
    _archival_preservation_assert_context_keys(
        res_manual, ["policy", "eligible_docs", "total_eligible", "on_hold_count", "page_obj"]
    )
    assert res_manual.context["total_eligible"] == 0
    assert "Inactive Policy:" in manual_html  # M4 banner

    missing_age_pol = _archival_preservation_make_policy(
        tenant_a, admin_user, "PREV-NOAGE", trigger_type="age_modified", age_threshold_days=None
    )
    res_noage = client_a.get(reverse("documents:archive_policy_preview", args=[missing_age_pol.pk]))
    assert res_noage.status_code == 200
    assert res_noage.context["total_eligible"] == 0

    age_pol = _archival_preservation_make_policy(
        tenant_a, admin_user, "PREV-AGE", trigger_type="age_modified", age_threshold_days=30
    )
    res_age = client_a.get(reverse("documents:archive_policy_preview", args=[age_pol.pk]))
    assert res_age.status_code == 200
    assert [d.pk for d in res_age.context["eligible_docs"]] == [old_doc.pk]
    assert res_age.context["total_eligible"] == 1
    assert res_age.context["on_hold_count"] == 1
    assert new_doc.title not in res_age.content.decode()
    assert archived_doc.title not in res_age.content.decode()

    # event_cutoff matches only docs with cutoff/pending_disposition RecordDeclaration
    sched = RetentionSchedule.objects.create(
        tenant=tenant_a,
        name="Preview Retention",
        code="RET-PREV-1",
        compliance_framework="general",
        retention_mode="modifiable",
        retention_period_years=5,
        cutoff_rule="fiscal_year_end",
        disposition_action="archive",
        is_active=True,
    )
    RecordDeclaration.objects.create(
        tenant=tenant_a, document=old_doc, retention_schedule=sched,
        declared_by=admin_user, record_status="cutoff",
    )
    RecordDeclaration.objects.create(
        tenant=tenant_a, document=new_doc, retention_schedule=sched,
        declared_by=admin_user, record_status="active",
    )
    cutoff_pol = _archival_preservation_make_policy(
        tenant_a, admin_user, "PREV-CUT", trigger_type="event_cutoff", age_threshold_days=None
    )
    res_cutoff = client_a.get(reverse("documents:archive_policy_preview", args=[cutoff_pol.pk]))
    assert [d.pk for d in res_cutoff.context["eligible_docs"]] == [old_doc.pk]

    # event_workflow_completed matches only docs with approved DocumentApprovalWorkflow
    DocumentApprovalWorkflow.objects.create(
        tenant=tenant_a, document=new_doc, title="Approved WF", status="approved", initiator=admin_user
    )
    DocumentApprovalWorkflow.objects.create(
        tenant=tenant_a, document=old_doc, title="Pending WF", status="pending", initiator=admin_user
    )
    wf_pol = _archival_preservation_make_policy(
        tenant_a, admin_user, "PREV-WF", trigger_type="event_workflow_completed", age_threshold_days=None
    )
    res_wf = client_a.get(reverse("documents:archive_policy_preview", args=[wf_pol.pk]))
    assert [d.pk for d in res_wf.context["eligible_docs"]] == [new_doc.pk]


# ---------------------------------------------------------------------------
# 6. Dedicated actions: verify_fixity, vault_lock, anchor, export_manifest
# ---------------------------------------------------------------------------


def test_archival_preservation_verify_fixity_states_and_ua_truncation(
    client_a, tenant_a, admin_user, settings, tmp_path,
):
    settings.MEDIA_ROOT = str(tmp_path)
    doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Fixity Doc")

    # 1) No attached file -> unverified
    ver_no_file = _archival_preservation_make_version(tenant_a, doc, admin_user, label="1.0")
    pkg_no_file = _archival_preservation_make_package(tenant_a, admin_user, doc, version=ver_no_file)
    res1 = client_a.post(reverse("documents:archival_package_verify_fixity", args=[pkg_no_file.pk]))
    assert res1.status_code == 302
    pkg_no_file.refresh_from_db()
    assert pkg_no_file.fixity_status == "unverified"
    assert pkg_no_file.fixity_check_count == 1

    # 2) Matching file + 300-char User-Agent -> valid + UA truncated <= 255 (I2)
    payload_bytes = b"immutable archival payload bytes 13.14"
    real_sha = hashlib.sha256(payload_bytes).hexdigest()
    uploaded = SimpleUploadedFile("archival.bin", payload_bytes, content_type="application/octet-stream")
    ver_real = _archival_preservation_make_version(tenant_a, doc, admin_user, label="2.0", file=uploaded)
    pkg_valid = _archival_preservation_make_package(
        tenant_a, admin_user, doc, version=ver_real, expected_checksum=real_sha
    )
    long_ua = "U" * 300
    res2 = client_a.post(
        reverse("documents:archival_package_verify_fixity", args=[pkg_valid.pk]),
        HTTP_USER_AGENT=long_ua,
    )
    assert res2.status_code == 302
    pkg_valid.refresh_from_db()
    assert pkg_valid.fixity_status == "valid"
    assert pkg_valid.last_computed_checksum == real_sha
    audit_valid = DocumentAuditTrail.objects.filter(
        tenant=tenant_a, document=doc, action_type="fixity_verified", is_success=True
    ).order_by("-id").first()
    assert audit_valid is not None
    assert len(audit_valid.user_agent) == 255

    # 3) Mismatching checksum -> mismatch
    pkg_mismatch = _archival_preservation_make_package(
        tenant_a, admin_user, doc, version=ver_real, expected_checksum="0" * 64
    )
    res3 = client_a.post(reverse("documents:archival_package_verify_fixity", args=[pkg_mismatch.pk]))
    assert res3.status_code == 302
    pkg_mismatch.refresh_from_db()
    assert pkg_mismatch.fixity_status == "mismatch"
    assert DocumentAuditTrail.objects.filter(
        tenant=tenant_a, document=doc, action_type="fixity_mismatch", is_success=False
    ).exists()


def test_archival_preservation_advance_vault_lock_two_step(client_a, tenant_a, admin_user, document, document_version):
    pkg = _archival_preservation_make_package(
        tenant_a, admin_user, document, version=document_version,
        worm_mode="compliance", worm_retain_until=timezone.now().date() + timedelta(days=365),
        vault_lock_state="unlocked", expected_checksum="e" * 64,
    )
    url = reverse("documents:archival_package_advance_vault_lock", args=[pkg.pk])

    res1 = client_a.post(url)
    assert res1.status_code == 302
    pkg.refresh_from_db()
    assert pkg.vault_lock_state == "lock_in_progress"
    assert pkg.is_worm_locked is False

    res2 = client_a.post(url)
    assert res2.status_code == 302
    pkg.refresh_from_db()
    assert pkg.vault_lock_state == "locked_immutable"
    assert pkg.is_worm_locked is True
    assert pkg.vault_locked_by == admin_user
    assert pkg.vault_locked_at is not None
    assert DocumentAuditTrail.objects.filter(tenant=tenant_a, document=document, action_type="worm_locked").exists()


def test_archival_preservation_anchor_methods_and_reanchor_refused(client_a, tenant_a, admin_user, document, document_version):
    pkg_int = _archival_preservation_make_package(tenant_a, admin_user, document, version=document_version)
    url_int = reverse("documents:archival_package_anchor", args=[pkg_int.pk])

    res_bad = client_a.post(url_int, {"anchor_method": "not_a_method"})
    assert res_bad.status_code == 302
    pkg_int.refresh_from_db()
    assert pkg_int.anchor_status == "not_anchored"

    res_ok = client_a.post(url_int, {"anchor_method": "internal_chain_hash"})
    assert res_ok.status_code == 302
    pkg_int.refresh_from_db()
    assert pkg_int.anchor_status == "anchored"
    assert pkg_int.anchored_at is not None
    first_root = pkg_int.anchor_merkle_root
    assert len(first_root) == 64

    # I4: re-anchoring an already-anchored package is refused
    res_reanchor = client_a.post(url_int, {"anchor_method": "rfc_3161_tsa"})
    assert res_reanchor.status_code == 302
    pkg_int.refresh_from_db()
    assert pkg_int.anchor_method == "internal_chain_hash"
    assert pkg_int.anchor_status == "anchored"
    assert pkg_int.anchor_merkle_root == first_root

    # External TSA method stays pending_confirmation with external_submitted=False
    pkg_tsa = _archival_preservation_make_package(tenant_a, admin_user, document, version=document_version)
    res_tsa = client_a.post(
        reverse("documents:archival_package_anchor", args=[pkg_tsa.pk]),
        {"anchor_method": "rfc_3161_tsa"},
    )
    assert res_tsa.status_code == 302
    pkg_tsa.refresh_from_db()
    assert pkg_tsa.anchor_status == "pending_confirmation"
    assert pkg_tsa.anchored_at is None
    assert pkg_tsa.anchor_proof_json.get("external_submitted") is False


def test_archival_preservation_export_manifest_streaming_headers_and_audit(client_a, tenant_a, archival_preservation_package):
    res = client_a.get(reverse("documents:archival_package_export_manifest", args=[archival_preservation_package.pk]))
    assert res.status_code == 200
    assert res["Content-Type"] == "application/json"
    _archival_preservation_assert_sensitive_headers(res)
    assert f"{archival_preservation_package.number}-manifest.json" in res["Content-Disposition"]

    body = _archival_preservation_read_streaming_body(res)
    data = json.loads(body)
    for key in [
        "package_number", "title", "document_number", "oais_status",
        "expected_checksum", "fixity_status", "worm_mode",
        "vault_lock_state", "premis_events", "bag_manifest", "exported_at",
    ]:
        assert key in data
    assert data["package_number"] == archival_preservation_package.number

    assert DocumentAuditTrail.objects.filter(
        tenant=tenant_a,
        document=archival_preservation_package.document,
        action_type="downloaded",
        details_json__event="manifest_exported",
    ).exists()


# ---------------------------------------------------------------------------
# 7. Dedicated actions: FormatMigrationJob complete & cancel (C5, M2)
# ---------------------------------------------------------------------------


def test_archival_preservation_migration_complete_and_cancel_workflows(
    client_a, tenant_a, admin_user, document, document_version, archival_preservation_package,
):
    job_invalid = _archival_preservation_make_migration(
        tenant_a, admin_user, document, document_version, archival_package=archival_preservation_package
    )
    client_a.post(
        reverse("documents:format_migration_job_complete", args=[job_invalid.pk]),
        {"validation_status": "totally_invalid"},
    )
    job_invalid.refresh_from_db()
    assert job_invalid.job_status == "queued"

    # not_validated -> completed_with_warnings (C5)
    client_a.post(
        reverse("documents:format_migration_job_complete", args=[job_invalid.pk]),
        {"validation_status": "not_validated"},
    )
    job_invalid.refresh_from_db()
    assert job_invalid.job_status == "completed_with_warnings"

    # passed -> completed & appends PREMIS event to linked package
    archival_preservation_package.refresh_from_db()
    before_events = len(archival_preservation_package.premis_events_json or [])
    job_pass = _archival_preservation_make_migration(
        tenant_a, admin_user, document, document_version, archival_package=archival_preservation_package
    )
    client_a.post(
        reverse("documents:format_migration_job_complete", args=[job_pass.pk]),
        {"validation_status": "passed"},
    )
    job_pass.refresh_from_db()
    archival_preservation_package.refresh_from_db()
    assert job_pass.job_status == "completed"
    assert job_pass.premis_event_recorded is True
    assert len(archival_preservation_package.premis_events_json) == before_events + 1
    assert archival_preservation_package.premis_events_json[-1]["event_type"] == "format_migration"

    # failed -> failed
    job_fail = _archival_preservation_make_migration(tenant_a, admin_user, document, document_version)
    client_a.post(
        reverse("documents:format_migration_job_complete", args=[job_fail.pk]),
        {"validation_status": "failed"},
    )
    job_fail.refresh_from_db()
    assert job_fail.job_status == "failed"

    # cancel -> cancelled + DocumentAuditTrail (M2)
    job_cancel = _archival_preservation_make_migration(tenant_a, admin_user, document, document_version)
    client_a.post(reverse("documents:format_migration_job_cancel", args=[job_cancel.pk]))
    job_cancel.refresh_from_db()
    assert job_cancel.job_status == "cancelled"
    assert DocumentAuditTrail.objects.filter(
        tenant=tenant_a,
        document=document,
        action_type="format_migrated",
        is_success=False,
        failure_reason="cancelled",
    ).exists()


# ---------------------------------------------------------------------------
# 8. Dedicated actions: ArchiveRetrievalRequest lifecycle & grant view
# ---------------------------------------------------------------------------


def test_archival_preservation_retrieval_approve_hold_warning_and_reject_deactivates_grant(
    client_a, tenant_a, admin_user, document, archival_preservation_package,
):
    hold = _archival_preservation_make_legal_hold(tenant_a, document, admin_user, matter_name="SEC Inquiry Alpha")
    req = _archival_preservation_make_retrieval(tenant_a, admin_user, archival_preservation_package)

    # I9: active-hold warning banner on detail before approve
    detail_before = client_a.get(reverse("documents:archive_retrieval_request_detail", args=[req.pk]))
    assert detail_before.status_code == 200
    assert "Active Legal Hold Warning (1)" in detail_before.content.decode()
    assert hold.matter_name in detail_before.content.decode()

    res_app = client_a.post(reverse("documents:archive_retrieval_request_approve", args=[req.pk]))
    assert res_app.status_code == 302
    req.refresh_from_db()
    assert req.status == "approved"
    assert req.legal_hold_checked is True
    audit_app = DocumentAuditTrail.objects.filter(
        tenant=tenant_a, document=document, action_type="workflow_approved"
    ).order_by("-id").first()
    assert audit_app is not None
    assert audit_app.details_json.get("active_hold_count") == 1

    # C1: reject deactivates any active grant on an approved request
    req.issue_grant("StrongGrantPass123!", duration_hours=24, max_downloads=3, allow_download=True)
    assert req.is_grant_active is True
    res_rej = client_a.post(
        reverse("documents:archive_retrieval_request_reject", args=[req.pk]),
        {"rejection_reason": "Superseded by counsel directive."},
    )
    assert res_rej.status_code == 302
    req.refresh_from_db()
    assert req.status == "rejected"
    assert req.is_grant_active is False
    assert req.revoked_by == admin_user
    assert req.revoked_at is not None


def test_archival_preservation_retrieval_mark_ready_sets_due_and_cooldown(
    client_a, tenant_a, admin_user, document, archival_preservation_package,
):
    req = _archival_preservation_make_retrieval(
        tenant_a, admin_user, archival_preservation_package, status="approved", access_duration_hours=48
    )
    res = client_a.post(reverse("documents:archive_retrieval_request_mark_ready", args=[req.pk]))
    assert res.status_code == 302
    req.refresh_from_db()
    assert req.status == "ready"
    assert req.rehydrated_at is not None
    assert req.ready_at is not None
    assert req.re_archive_due_at is not None
    assert req.cooldown_until is not None
    expected_days = archival_preservation_package.policy.cooldown_days
    assert abs((req.cooldown_until - req.ready_at).days - expected_days) <= 1


def test_archival_preservation_issue_grant_pop_once_headers_and_allow_download_preserved(
    client_a, tenant_a, admin_user, archival_preservation_package,
):
    req = _archival_preservation_make_retrieval(
        tenant_a, admin_user, archival_preservation_package, status="ready", allow_download=True
    )
    # I6: omit allow_download from POST -> existing True must be preserved
    res_issue = client_a.post(
        reverse("documents:archive_retrieval_request_issue_grant", args=[req.pk]),
        {"duration_hours": 24, "max_downloads": 2},
    )
    assert res_issue.status_code == 302
    req.refresh_from_db()
    assert req.allow_download is True
    assert req.is_grant_active is True

    # L25 + I14: first GET reveals one-time credentials with sensitive headers
    detail_url = reverse("documents:archive_retrieval_request_detail", args=[req.pk])
    first_get = client_a.get(detail_url)
    assert first_get.status_code == 200
    _archival_preservation_assert_sensitive_headers(first_get)
    assert first_get.context["grant_reveal"] is not None
    passcode = first_get.context["grant_reveal"]["passcode"]
    assert passcode in first_get.content.decode()
    assert req.access_token in first_get.content.decode()

    # Second GET must NOT reveal credentials again (pop-once)
    second_get = client_a.get(detail_url)
    assert second_get.status_code == 200
    assert second_get.context["grant_reveal"] is None
    assert passcode not in second_get.content.decode()


def test_archival_preservation_revoke_grant_refused_when_inactive_and_works_when_active(
    client_a, tenant_a, admin_user, archival_preservation_package,
):
    req = _archival_preservation_make_retrieval(
        tenant_a, admin_user, archival_preservation_package, status="approved"
    )
    # I10: revoking when no active grant must leave status untouched
    res_noop = client_a.post(reverse("documents:archive_retrieval_request_revoke_grant", args=[req.pk]))
    assert res_noop.status_code == 302
    req.refresh_from_db()
    assert req.status == "approved"

    # Active grant -> revokes cleanly
    req.issue_grant("ValidRevokePass123!", duration_hours=12, max_downloads=2, allow_download=False)
    res_rev = client_a.post(reverse("documents:archive_retrieval_request_revoke_grant", args=[req.pk]))
    assert res_rev.status_code == 302
    req.refresh_from_db()
    assert req.status == "revoked"
    assert req.is_grant_active is False
    assert req.revoked_at is not None


# ---------------------------------------------------------------------------
# 9. Template rendering polish (I7, I18, I19, I20, I21)
# ---------------------------------------------------------------------------


def test_archival_preservation_premis_badges_and_pretty_json(
    client_a, tenant_a, admin_user, document, document_version,
):
    pkg = _archival_preservation_make_package(
        tenant_a, admin_user, document, version=document_version,
        bag_manifest_json={"z_key": 2, "a_key": 1},
        premis_agents_json=[{"id": "ag1", "role": "archivist"}],
        premis_rights_json={"basis": "statute"},
        premis_events_json=[
            {"event_type": "norm_check", "outcome": "passed", "detail": "ok", "actor": "Sys", "timestamp": "2026-01-01"},
            {"event_type": "chain_anchor", "outcome": "anchored", "detail": "ok", "actor": "Sys", "timestamp": "2026-01-02"},
            {"event_type": "fixity_run", "outcome": "failed", "detail": "bad", "actor": "Sys", "timestamp": "2026-01-03"},
            {"event_type": "initial", "outcome": "unverified", "detail": "pending", "actor": "Sys", "timestamp": "2026-01-04"},
        ],
    )
    res = client_a.get(reverse("documents:archival_package_detail", args=[pkg.pk]))
    assert res.status_code == 200
    html = res.content.decode()
    _archival_preservation_assert_clean_html(html)
    # I19: outcome badge colors
    assert '<span class="badge badge-green">passed</span>' in html
    assert '<span class="badge badge-green">anchored</span>' in html
    assert '<span class="badge badge-red">failed</span>' in html
    assert '<span class="badge badge-slate">unverified</span>' in html
    # I18: pretty-printed JSON (sorted keys + indentation), not raw dict repr
    expected_bag = json.dumps({"z_key": 2, "a_key": 1}, indent=2, sort_keys=True)
    assert res.context["bag_manifest_pretty"] == expected_bag
    assert "&quot;a_key&quot;: 1" in html
    assert "&#x27;a_key&#x27;" not in html

    job = _archival_preservation_make_migration(
        tenant_a, admin_user, document, document_version,
        validation_report_json={"z_err": 0, "a_pass": 5},
    )
    jres = client_a.get(reverse("documents:format_migration_job_detail", args=[job.pk]))
    assert jres.status_code == 200
    jhtml = jres.content.decode()
    expected_report = json.dumps({"z_err": 0, "a_pass": 5}, indent=2, sort_keys=True)
    assert jres.context["validation_report_pretty"] == expected_report
    assert "&quot;a_pass&quot;: 5" in jhtml


def test_archival_preservation_expired_and_exhausted_grant_labels_and_grant_view(
    client, client_a, tenant_a, admin_user, archival_preservation_package, archival_preservation_grant_request,
):
    cache.clear()
    exp_req = _archival_preservation_make_retrieval(
        tenant_a, admin_user, archival_preservation_package, status="ready", title="Expired Grant Req"
    )
    exp_req.issue_grant("ExpiredGrantPass1!", duration_hours=1, max_downloads=5)
    ArchiveRetrievalRequest.objects.filter(pk=exp_req.pk).update(
        grant_expires_at=timezone.now() - timedelta(minutes=5)
    )

    exh_req = _archival_preservation_make_retrieval(
        tenant_a, admin_user, archival_preservation_package, status="ready", title="Exhausted Grant Req"
    )
    exh_req.issue_grant("ExhaustedGrantPass1!", duration_hours=24, max_downloads=1)
    ArchiveRetrievalRequest.objects.filter(pk=exh_req.pk).update(download_count=1)

    list_res = client_a.get(reverse("documents:archive_retrieval_request_list"))
    list_html = list_res.content.decode()
    assert "Expired" in list_html
    assert "Exhausted" in list_html

    exp_detail = client_a.get(reverse("documents:archive_retrieval_request_detail", args=[exp_req.pk]))
    assert '<span class="badge badge-muted">Expired</span>' in exp_detail.content.decode()
    exh_detail = client_a.get(reverse("documents:archive_retrieval_request_detail", args=[exh_req.pk]))
    assert '<span class="badge badge-amber">Exhausted</span>' in exh_detail.content.decode()

    # I7 + I21: grant_view uses dark:, has NO .card-footer, and discloses Metadata Only
    grant_url = reverse(
        "documents:archive_retrieval_request_grant_view",
        args=[archival_preservation_grant_request.access_token],
    )
    locked_res = client.get(grant_url)
    assert locked_res.status_code == 200
    _archival_preservation_assert_sensitive_headers(locked_res)
    locked_html = locked_res.content.decode()
    assert "dark:" in locked_html
    assert "card-footer" not in locked_html
    assert "Metadata View Only" in locked_html

    unlocked_res = client.post(grant_url, {"passcode": archival_preservation_grant_request._raw_passcode})
    assert unlocked_res.status_code == 200
    _archival_preservation_assert_sensitive_headers(unlocked_res)
    unlocked_html = unlocked_res.content.decode()
    assert "Metadata Only:" in unlocked_html
    assert "No binary file download or document content preview" in unlocked_html
    assert "card-footer" not in unlocked_html
    assert archival_preservation_grant_request.archival_package.number in unlocked_html


# ---------------------------------------------------------------------------
# 10. Row-count invariance N+1 tests: N=4 vs N=10 identical query counts (L58)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url_name",
    [
        "documents:archive_policy_list",
        "documents:archival_package_list",
        "documents:format_migration_job_list",
        "documents:archive_retrieval_request_list",
        "documents:archival_worm_vault",
        "documents:archival_search",
    ],
)
def test_archival_preservation_list_query_count_invariant_n4_vs_n10(client_a, tenant_a, admin_user, url_name):
    url = reverse(url_name)
    docs = [_archival_preservation_make_doc(tenant_a, admin_user, title=f"N1 Doc {i}") for i in range(10)]
    vers = [_archival_preservation_make_version(tenant_a, docs[i], admin_user) for i in range(10)]
    vols = [_archival_preservation_make_volume(tenant_a, f"VOLN{i}") for i in range(10)]

    def _add_row(i):
        pol = _archival_preservation_make_policy(
            tenant_a, admin_user, f"POLN-{i:02d}",
            trigger_type="manual", age_threshold_days=None, target_volume=vols[i],
        )
        pkg = _archival_preservation_make_package(
            tenant_a, admin_user, docs[i], version=vers[i], policy=pol, storage_volume=vols[i],
            title=f"PKGN-{i:02d}",
        )
        _archival_preservation_make_migration(tenant_a, admin_user, docs[i], vers[i], archival_package=pkg, policy=pol)
        _archival_preservation_make_retrieval(tenant_a, admin_user, pkg, title=f"RETN-{i:02d}")

    for i in range(4):
        _add_row(i)

    # Warm-up request to stabilize session/middleware cache state
    assert client_a.get(url).status_code == 200
    with CaptureQueriesContext(connection) as ctx_4:
        res_4 = client_a.get(url)
    assert res_4.status_code == 200

    for i in range(4, 10):
        _add_row(i)

    with CaptureQueriesContext(connection) as ctx_10:
        res_10 = client_a.get(url)
    assert res_10.status_code == 200

    assert len(ctx_10) == len(ctx_4), (
        f"N+1 detected on {url_name}: N=4 ran {len(ctx_4)} queries, N=10 ran {len(ctx_10)} queries"
    )
