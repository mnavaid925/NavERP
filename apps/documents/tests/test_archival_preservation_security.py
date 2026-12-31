"""Security, RBAC, IDOR, WORM, Legal Hold, Public Grant, and XSS tests for 13.14 Archival & Preservation."""
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib import admin as django_admin
from django.contrib.messages import get_messages
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.core.models import DataArchive, OrgUnit, Party, RestoreRecord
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
from apps.documents.models.StorageRepository.DocumentFolders import DocumentFolder
from apps.documents.models.StorageRepository.StorageVolumes import StorageVolume
from apps.documents.models.VersionControl.Documents import Document
from apps.documents.models.VersionControl.DocumentVersions import DocumentVersion
from apps.documents.models.WorkflowAutomation.DocumentProcessDefinitions import (
    DocumentProcessDefinition,
)
from apps.documents.views.ArchivalPreservation.ArchiveRetrievalRequests import REVEAL_SESSION_KEY
from apps.tenants.models import EncryptionKey

pytestmark = pytest.mark.django_db

_XSS_PAYLOAD = "<script>alert(1)</script>"
_XSS_ESCAPED = "&lt;script&gt;alert(1)&lt;/script&gt;"
_SENSITIVE_HEADERS = {
    "Cache-Control": "no-store, private",
    "Pragma": "no-cache",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
}

# 35 authenticated routes across all 5 URL modules (grant_view is the 36th, public).
_ARCHIVAL_PRESERVATION_AUTH_GET_ROUTES = [
    ("documents:archival_worm_vault", False),
    ("documents:archival_search", False),
    ("documents:archival_dashboard", False),
    ("documents:archive_policy_list", False),
    ("documents:archive_policy_create", False),
    ("documents:archive_policy_detail", "policy"),
    ("documents:archive_policy_edit", "policy"),
    ("documents:archive_policy_preview", "policy"),
    ("documents:archival_package_list", False),
    ("documents:archival_package_create", False),
    ("documents:archival_package_detail", "package"),
    ("documents:archival_package_edit", "package"),
    ("documents:archival_package_export_manifest", "package"),
    ("documents:format_migration_job_list", False),
    ("documents:format_migration_job_create", False),
    ("documents:format_migration_job_detail", "migration"),
    ("documents:format_migration_job_edit", "migration"),
    ("documents:archive_retrieval_request_list", False),
    ("documents:archive_retrieval_request_create", False),
    ("documents:archive_retrieval_request_detail", "retrieval"),
    ("documents:archive_retrieval_request_edit", "retrieval"),
]

# 14 POST-only action / delete routes.
_ARCHIVAL_PRESERVATION_POST_ONLY_ROUTES = [
    ("documents:archive_policy_delete", "policy"),
    ("documents:archival_package_delete", "package"),
    ("documents:archival_package_verify_fixity", "package"),
    ("documents:archival_package_advance_vault_lock", "package"),
    ("documents:archival_package_anchor", "package"),
    ("documents:format_migration_job_delete", "migration"),
    ("documents:format_migration_job_complete", "migration"),
    ("documents:format_migration_job_cancel", "migration"),
    ("documents:archive_retrieval_request_delete", "retrieval"),
    ("documents:archive_retrieval_request_approve", "retrieval"),
    ("documents:archive_retrieval_request_reject", "retrieval"),
    ("documents:archive_retrieval_request_mark_ready", "retrieval"),
    ("documents:archive_retrieval_request_issue_grant", "retrieval"),
    ("documents:archive_retrieval_request_revoke_grant", "retrieval"),
]

# 10 @tenant_admin_required routes.
_ARCHIVAL_PRESERVATION_ADMIN_ONLY_ROUTES = [
    ("documents:archive_policy_create", "GET", False),
    ("documents:archive_policy_create", "POST", False),
    ("documents:archive_policy_edit", "GET", "policy"),
    ("documents:archive_policy_edit", "POST", "policy"),
    ("documents:archive_policy_delete", "POST", "policy"),
    ("documents:archival_package_advance_vault_lock", "POST", "package"),
    ("documents:archival_package_anchor", "POST", "package"),
    ("documents:archive_retrieval_request_approve", "POST", "retrieval"),
    ("documents:archive_retrieval_request_reject", "POST", "retrieval"),
    ("documents:archive_retrieval_request_mark_ready", "POST", "retrieval"),
    ("documents:archive_retrieval_request_issue_grant", "POST", "retrieval"),
    ("documents:archive_retrieval_request_revoke_grant", "POST", "retrieval"),
]


# ---------------------------------------------------------------------------
# Helpers (prefixed _archival_preservation_*)
# ---------------------------------------------------------------------------


def _archival_preservation_read_body(response):
    if getattr(response, "streaming", False):
        return b"".join(response.streaming_content).decode("utf-8")
    return response.content.decode("utf-8")


def _archival_preservation_assert_login_redirect(response):
    assert response.status_code == 302
    assert "/login" in response["Location"]


def _archival_preservation_assert_sensitive_headers(response):
    cc = response.get("Cache-Control", "")
    cc_directives = {part.strip().lower() for part in cc.split(",") if part.strip()}
    assert {"no-store", "private"}.issubset(cc_directives), (
        f"Expected Cache-Control to include no-store and private, got {cc!r}"
    )
    for header, expected in _SENSITIVE_HEADERS.items():
        if header == "Cache-Control":
            continue
        assert response.get(header) == expected, (
            f"Expected {header}={expected!r}, got {response.get(header)!r}"
        )


def _archival_preservation_resolve_url(name, target_kind, objects):
    if not target_kind:
        return reverse(name)
    return reverse(name, args=[objects[target_kind].pk])


def _archival_preservation_make_doc(tenant, owner, title="13.14 Sec Doc", **kwargs):
    defaults = {
        "document_type": "sop",
        "classification": "confidential",
        "status": "published",
    }
    defaults.update(kwargs)
    return Document.objects.create(tenant=tenant, title=title, owner=owner, **defaults)


def _archival_preservation_make_version(tenant, doc, author, label="2.0.0", major=2, minor=0):
    return DocumentVersion.objects.create(
        tenant=tenant,
        document=doc,
        version_label=label,
        major_number=major,
        minor_number=minor,
        patch_number=0,
        version_type="major",
        status="approved",
        author=author,
    )


def _archival_preservation_make_folder(tenant, owner, name="13.14 Sec Folder", slug=None):
    return DocumentFolder.objects.create(
        tenant=tenant,
        name=name,
        slug=slug or name.lower().replace(" ", "-").replace(".", ""),
        owner=owner,
        is_active=True,
    )


def _archival_preservation_make_volume(tenant, code="VOL-SEC-1", name="13.14 Sec Volume"):
    return StorageVolume.objects.create(
        tenant=tenant,
        name=name,
        code=code,
        backend_type="local_filesystem",
        base_path=f"/var/storage/{code.lower()}",
        tier="cold",
        is_active=True,
    )


def _archival_preservation_make_retention_schedule(tenant, code="RET-SEC-1"):
    return RetentionSchedule.objects.create(
        tenant=tenant,
        name=f"Retention {code}",
        code=code,
        retention_period_years=7,
        compliance_framework="iso_15489",
        retention_mode="modifiable",
    )


def _archival_preservation_make_record_declaration(tenant, doc, user, schedule=None):
    if schedule is None:
        schedule = _archival_preservation_make_retention_schedule(
            tenant, code=f"RET-RD-{tenant.pk}-{doc.pk}"
        )
    return RecordDeclaration.objects.create(
        tenant=tenant,
        document=doc,
        retention_schedule=schedule,
        declared_by=user,
        record_status="active",
    )


def _archival_preservation_make_workflow(tenant, owner, code="DBPM-SEC-1"):
    return DocumentProcessDefinition.objects.create(
        tenant=tenant,
        name=f"Workflow {code}",
        code=code,
        owner=owner,
        status="draft",
    )


def _archival_preservation_make_org_unit(tenant, name="13.14 Sec Unit"):
    return OrgUnit.objects.create(tenant=tenant, name=name, kind="department")


def _archival_preservation_make_data_archive(tenant, name="13.14 Sec DataArchive"):
    return DataArchive.objects.create(
        tenant=tenant,
        name=name,
        location=f"s3://archive/{name.lower().replace(' ', '-')}",
    )


def _archival_preservation_make_encryption_key(tenant, name="13.14 Sec Key"):
    return EncryptionKey.objects.create(
        tenant=tenant,
        name=name,
        prefix="encsec",
        key_hash="e" * 64,
        status="active",
    )


def _archival_preservation_make_party(tenant, name="13.14 Sec Party"):
    return Party.objects.create(tenant=tenant, name=name, kind="organization")


def _archival_preservation_make_restore_record(tenant, reason="13.14 Sec Restore"):
    return RestoreRecord.objects.create(tenant=tenant, reason=reason)


def _archival_preservation_make_legal_hold(
    tenant, doc, placed_by, matter_name="Sec Hold Matter", matter_number="MAT-SEC-1", is_active=True
):
    return DocumentLegalHold.objects.create(
        tenant=tenant,
        document=doc,
        matter_name=matter_name,
        matter_number=matter_number,
        hold_reason="litigation",
        placed_by=placed_by,
        is_active=is_active,
    )


def _archival_preservation_make_package(tenant, owner, doc, **kwargs):
    defaults = {
        "title": "13.14 Sec Package",
        "package_type": "aip",
        "package_format": "bagit",
        "oais_status": "preserved_aip",
        "checksum_algorithm": "sha256",
        "expected_checksum": "d" * 64,
        "worm_mode": "none",
        "vault_lock_state": "unlocked",
    }
    defaults.update(kwargs)
    pkg = ArchivalPackage(tenant=tenant, archived_by=owner, document=doc, **defaults)
    pkg.save()
    return pkg


def _archival_preservation_make_migration(tenant, owner, doc, src_ver, **kwargs):
    defaults = {
        "migration_type": "pdf_a_conversion",
        "job_status": "queued",
        "target_format": "pdf_a_2b",
        "conversion_engine": "manual_upload",
        "validation_status": "not_validated",
    }
    defaults.update(kwargs)
    job = FormatMigrationJob(
        tenant=tenant,
        document=doc,
        source_version=src_ver,
        requested_by=owner,
        **defaults,
    )
    job.save()
    return job


def _archival_preservation_make_retrieval(tenant, owner, pkg, **kwargs):
    defaults = {
        "title": "13.14 Sec Retrieval",
        "document": pkg.document,
        "request_type": "external_access_grant",
        "retrieval_tier": "standard",
        "status": "requested",
        "business_justification": "Security verification retrieval.",
        "access_duration_hours": 48,
        "max_downloads": 3,
    }
    defaults.update(kwargs)
    req = ArchiveRetrievalRequest(
        tenant=tenant,
        requested_by=owner,
        archival_package=pkg,
        **defaults,
    )
    req.save()
    return req


def _archival_preservation_policy_payload(**overrides):
    data = {
        "name": "Sec Test Policy",
        "code": "ARCH-SEC-NEW",
        "description": "Security test archival policy.",
        "trigger_type": "age_modified",
        "age_threshold_days": 30,
        "target_document_type": "all",
        "min_classification": "internal",
        "default_target_format": "pdf_a_2b",
        "default_package_format": "bagit",
        "default_worm_mode": "governance",
        "default_worm_retention_years": 7,
        "auto_normalize_on_archive": True,
        "auto_anchor_on_archive": False,
        "requires_approval": False,
        "default_rehydration_tier": "standard",
        "cooldown_days": 120,
        "fixity_check_interval_days": 90,
        "is_active": True,
        "priority": 50,
    }
    data.update(overrides)
    return data


def _archival_preservation_package_payload(doc, **overrides):
    data = {
        "title": "Sec Test Package",
        "document": doc.pk,
        "package_type": "aip",
        "package_format": "bagit",
        "storage_location": "cold/sec/pkg",
        "archive_size_bytes": 1024,
        "detected_mime_type": "application/pdf",
        "pronom_puid": "fmt/477",
        "preservation_format": "pdf_a_2b",
        "format_risk_level": "low",
        "checksum_algorithm": "sha256",
        "expected_checksum": "a" * 64,
        "worm_mode": "none",
    }
    data.update(overrides)
    return data


def _archival_preservation_migration_payload(doc, src_ver, **overrides):
    data = {
        "document": doc.pk,
        "source_version": src_ver.pk,
        "migration_type": "pdf_a_conversion",
        "source_format": "DOCX",
        "target_format": "pdf_a_2b",
        "keep_original_bitstream": True,
        "conversion_engine": "manual_upload",
        "validation_status": "not_validated",
    }
    data.update(overrides)
    return data


def _archival_preservation_retrieval_payload(pkg, doc, **overrides):
    data = {
        "title": "Sec Test Retrieval",
        "archival_package": pkg.pk,
        "document": doc.pk,
        "request_type": "external_access_grant",
        "retrieval_tier": "standard",
        "estimated_sla_hours": "12.00",
        "business_justification": "Legitimate audit review.",
        "access_duration_hours": 48,
        "max_downloads": 5,
    }
    data.update(overrides)
    return data


def _archival_preservation_make_superuser(tenant):
    return User.objects.create_superuser(
        email="super_sec1314@acme.com",
        username="super_sec1314",
        password="SuperPassword123!",
        tenant=tenant,
    )


@pytest.fixture
def archival_preservation_clear_cache():
    cache.clear()
    try:
        yield
    finally:
        cache.clear()


# ---------------------------------------------------------------------------
# 1. Unauthenticated redirects (35 auth routes), public grant_view, GET->405
# ---------------------------------------------------------------------------


class TestArchivalPreservationAuthAndMethods:
    def test_archival_preservation_route_inventory_counts(self):
        assert len(_ARCHIVAL_PRESERVATION_AUTH_GET_ROUTES) == 21
        assert len(_ARCHIVAL_PRESERVATION_POST_ONLY_ROUTES) == 14
        assert len(_ARCHIVAL_PRESERVATION_AUTH_GET_ROUTES) + len(_ARCHIVAL_PRESERVATION_POST_ONLY_ROUTES) == 35

    @pytest.mark.parametrize("url_name,target_kind", _ARCHIVAL_PRESERVATION_AUTH_GET_ROUTES)
    def test_archival_preservation_unauthenticated_get_redirects_to_login(
        self,
        url_name,
        target_kind,
        archival_preservation_policy,
        archival_preservation_package,
        archival_preservation_migration_job,
        archival_preservation_retrieval_request,
    ):
        objects = {
            "policy": archival_preservation_policy,
            "package": archival_preservation_package,
            "migration": archival_preservation_migration_job,
            "retrieval": archival_preservation_retrieval_request,
        }
        url = _archival_preservation_resolve_url(url_name, target_kind, objects)
        anon = Client()
        _archival_preservation_assert_login_redirect(anon.get(url))

    @pytest.mark.parametrize("url_name,target_kind", _ARCHIVAL_PRESERVATION_POST_ONLY_ROUTES)
    def test_archival_preservation_unauthenticated_post_redirects_to_login(
        self,
        url_name,
        target_kind,
        archival_preservation_policy,
        archival_preservation_package,
        archival_preservation_migration_job,
        archival_preservation_retrieval_request,
    ):
        objects = {
            "policy": archival_preservation_policy,
            "package": archival_preservation_package,
            "migration": archival_preservation_migration_job,
            "retrieval": archival_preservation_retrieval_request,
        }
        url = _archival_preservation_resolve_url(url_name, target_kind, objects)
        anon = Client()
        _archival_preservation_assert_login_redirect(anon.post(url))

    def test_archival_preservation_grant_view_is_public_token_gated(
        self, archival_preservation_grant_request
    ):
        anon = Client()
        url = reverse(
            "documents:archive_retrieval_request_grant_view",
            args=[archival_preservation_grant_request.access_token],
        )
        res = anon.get(url)
        assert res.status_code == 200
        _archival_preservation_assert_sensitive_headers(res)
        bad_res = anon.get(
            reverse("documents:archive_retrieval_request_grant_view", args=["no-such-token-12345"])
        )
        assert bad_res.status_code == 404

    @pytest.mark.parametrize("url_name,target_kind", _ARCHIVAL_PRESERVATION_POST_ONLY_ROUTES)
    def test_archival_preservation_get_on_post_only_routes_returns_405(
        self,
        client_a,
        url_name,
        target_kind,
        archival_preservation_policy,
        archival_preservation_package,
        archival_preservation_migration_job,
        archival_preservation_retrieval_request,
    ):
        objects = {
            "policy": archival_preservation_policy,
            "package": archival_preservation_package,
            "migration": archival_preservation_migration_job,
            "retrieval": archival_preservation_retrieval_request,
        }
        url = _archival_preservation_resolve_url(url_name, target_kind, objects)
        assert client_a.get(url).status_code == 405


# ---------------------------------------------------------------------------
# 2. Cross-tenant IDOR -> 404 + Zero list/search/vault/dashboard leakage
# ---------------------------------------------------------------------------


class TestArchivalPreservationCrossTenantIsolation:
    @pytest.mark.parametrize(
        "url_name,target_kind",
        [
            ("documents:archive_policy_detail", "policy"),
            ("documents:archive_policy_edit", "policy"),
            ("documents:archive_policy_preview", "policy"),
            ("documents:archival_package_detail", "package"),
            ("documents:archival_package_edit", "package"),
            ("documents:archival_package_export_manifest", "package"),
            ("documents:format_migration_job_detail", "migration"),
            ("documents:format_migration_job_edit", "migration"),
            ("documents:archive_retrieval_request_detail", "retrieval"),
            ("documents:archive_retrieval_request_edit", "retrieval"),
        ],
    )
    def test_archival_preservation_idor_get_tenant_b_returns_404(
        self, client_a, archival_preservation_tenant_b_bundle, url_name, target_kind
    ):
        url = _archival_preservation_resolve_url(
            url_name, target_kind, archival_preservation_tenant_b_bundle
        )
        assert client_a.get(url).status_code == 404

    @pytest.mark.parametrize(
        "url_name,target_kind,post_data",
        [
            ("documents:archive_policy_edit", "policy", {"name": "Hacked"}),
            ("documents:archive_policy_delete", "policy", {}),
            ("documents:archival_package_edit", "package", {"title": "Hacked"}),
            ("documents:archival_package_delete", "package", {}),
            ("documents:archival_package_verify_fixity", "package", {}),
            ("documents:archival_package_advance_vault_lock", "package", {}),
            ("documents:archival_package_anchor", "package", {"anchor_method": "internal_chain_hash"}),
            ("documents:format_migration_job_edit", "migration", {"notes": "Hacked"}),
            ("documents:format_migration_job_delete", "migration", {}),
            ("documents:format_migration_job_complete", "migration", {"validation_status": "passed"}),
            ("documents:format_migration_job_cancel", "migration", {}),
            ("documents:archive_retrieval_request_edit", "retrieval", {"title": "Hacked"}),
            ("documents:archive_retrieval_request_delete", "retrieval", {}),
            ("documents:archive_retrieval_request_approve", "retrieval", {}),
            ("documents:archive_retrieval_request_reject", "retrieval", {"rejection_reason": "No"}),
            ("documents:archive_retrieval_request_mark_ready", "retrieval", {}),
            ("documents:archive_retrieval_request_issue_grant", "retrieval", {"grant_passcode": "HackedPass1234!"}),
            ("documents:archive_retrieval_request_revoke_grant", "retrieval", {}),
        ],
    )
    def test_archival_preservation_idor_post_tenant_b_returns_404_and_preserves_state(
        self, client_a, archival_preservation_tenant_b_bundle, url_name, target_kind, post_data
    ):
        bundle = archival_preservation_tenant_b_bundle
        url = _archival_preservation_resolve_url(url_name, target_kind, bundle)
        assert client_a.post(url, data=post_data).status_code == 404

        bundle["policy"].refresh_from_db()
        bundle["package"].refresh_from_db()
        bundle["migration"].refresh_from_db()
        bundle["retrieval"].refresh_from_db()
        assert bundle["policy"].name == "Tenant B Policy"
        assert bundle["package"].title == "Tenant B Secret AIP"
        assert bundle["package"].vault_lock_state == "unlocked"
        assert bundle["package"].anchor_status == "not_anchored"
        assert bundle["migration"].job_status == "queued"
        assert bundle["retrieval"].status == "requested"
        assert bundle["retrieval"].is_grant_active is False

    def test_archival_preservation_idor_bidirectional_tenant_b_blocked_from_tenant_a(
        self,
        client_b,
        archival_preservation_policy,
        archival_preservation_package,
        archival_preservation_migration_job,
        archival_preservation_retrieval_request,
    ):
        assert client_b.get(
            reverse("documents:archive_policy_detail", args=[archival_preservation_policy.pk])
        ).status_code == 404
        assert client_b.get(
            reverse("documents:archival_package_detail", args=[archival_preservation_package.pk])
        ).status_code == 404
        assert client_b.get(
            reverse("documents:archival_package_export_manifest", args=[archival_preservation_package.pk])
        ).status_code == 404
        assert client_b.get(
            reverse("documents:format_migration_job_detail", args=[archival_preservation_migration_job.pk])
        ).status_code == 404
        assert client_b.get(
            reverse("documents:archive_retrieval_request_detail", args=[archival_preservation_retrieval_request.pk])
        ).status_code == 404

    def test_archival_preservation_lists_search_vault_dashboard_never_leak_tenant_b(
        self,
        client_a,
        tenant_b,
        archival_preservation_policy,
        archival_preservation_package,
        archival_preservation_migration_job,
        archival_preservation_retrieval_request,
        archival_preservation_tenant_b_bundle,
    ):
        bundle = archival_preservation_tenant_b_bundle
        Document.objects.filter(pk=bundle["document"].pk).update(number="DOC-B99999")
        ArchivePolicy.objects.filter(pk=bundle["policy"].pk).update(number="DARC-B99999")
        ArchivalPackage.objects.filter(pk=bundle["package"].pk).update(number="DAIP-B99999")
        FormatMigrationJob.objects.filter(pk=bundle["migration"].pk).update(number="DMIG-B99999")
        ArchiveRetrievalRequest.objects.filter(pk=bundle["retrieval"].pk).update(number="DRHY-B99999")
        for key in ("document", "policy", "package", "migration", "retrieval"):
            bundle[key].refresh_from_db()
        vol_b = _archival_preservation_make_volume(tenant_b, code="VOL-B-SECRET", name="Globex Cold Vault")
        bundle["policy"].target_volume = vol_b
        bundle["policy"].save(update_fields=["target_volume"])
        bundle["package"].storage_volume = vol_b
        bundle["package"].pronom_puid = "fmt/999-secret"
        bundle["package"].save(update_fields=["storage_volume", "pronom_puid"])

        forbidden_markers = [
            "Tenant B Secret Document",
            "Tenant B Policy",
            "ARCH-B-01",
            "Tenant B Secret AIP",
            "Tenant B Retrieval",
            "Globex Cold Vault",
            "VOL-B-SECRET",
            "fmt/999-secret",
            bundle["document"].number,
            bundle["policy"].number,
            bundle["package"].number,
            bundle["migration"].number,
            bundle["retrieval"].number,
        ]
        urls = [
            reverse("documents:archive_policy_list"),
            reverse("documents:archival_package_list"),
            reverse("documents:format_migration_job_list"),
            reverse("documents:archive_retrieval_request_list"),
            reverse("documents:archival_search"),
            reverse("documents:archival_search") + "?q=Tenant+B",
            reverse("documents:archival_search") + f"?volume={vol_b.pk}",
            reverse("documents:archival_search") + f"?policy={bundle['policy'].pk}",
            reverse("documents:archival_worm_vault"),
            reverse("documents:archival_dashboard"),
        ]
        for url in urls:
            res = client_a.get(url)
            assert res.status_code == 200
            body = _archival_preservation_read_body(res)
            for marker in forbidden_markers:
                assert marker not in body, f"Cross-tenant leak of {marker!r} on {url}"

    def test_archival_preservation_policy_preview_excludes_tenant_b_documents(
        self, client_a, tenant_a, tenant_b, admin_user, admin_b
    ):
        old_ts = timezone.now() - timedelta(days=90)
        doc_a = _archival_preservation_make_doc(tenant_a, admin_user, title="Acme Aged Doc")
        doc_b = _archival_preservation_make_doc(tenant_b, admin_b, title="Globex Aged Secret")
        Document.objects.filter(pk=doc_a.pk).update(updated_at=old_ts)
        Document.objects.filter(pk=doc_b.pk).update(updated_at=old_ts, number="DOC-B88888")
        doc_b.refresh_from_db()
        pol = ArchivePolicy.objects.create(
            tenant=tenant_a,
            name="Acme Preview Policy",
            code="ARCH-PRV-A",
            trigger_type="age_modified",
            age_threshold_days=30,
            min_classification="public",
            target_document_type="all",
            owner=admin_user,
        )
        res = client_a.get(reverse("documents:archive_policy_preview", args=[pol.pk]))
        assert res.status_code == 200
        body = _archival_preservation_read_body(res)
        assert "Acme Aged Doc" in body
        assert "Globex Aged Secret" not in body
        assert doc_b.number not in body


# ---------------------------------------------------------------------------
# 3. Cross-tenant FK injection & mass-assignment protection via POST
# ---------------------------------------------------------------------------


class TestArchivalPreservationCrossTenantFKInjection:
    @pytest.mark.parametrize(
        "fk_field",
        ["target_folder", "retention_schedule", "target_volume", "workflow_definition", "department"],
    )
    def test_archival_preservation_policy_create_and_edit_reject_foreign_fks(
        self, client_a, tenant_b, admin_b, archival_preservation_policy, fk_field
    ):
        foreign_objs = {
            "target_folder": _archival_preservation_make_folder(tenant_b, admin_b, "Foreign Folder", "f-fold"),
            "retention_schedule": _archival_preservation_make_retention_schedule(tenant_b, "RET-B-INJ"),
            "target_volume": _archival_preservation_make_volume(tenant_b, "VOL-B-INJ", "Foreign Vol"),
            "workflow_definition": _archival_preservation_make_workflow(tenant_b, admin_b, "DBPM-B-INJ"),
            "department": _archival_preservation_make_org_unit(tenant_b, "Foreign Unit"),
        }
        foreign_obj = foreign_objs[fk_field]

        # Create
        create_payload = _archival_preservation_policy_payload(
            code=f"ARCH-INJ-{fk_field[:6].upper()}",
            **{fk_field: foreign_obj.pk},
        )
        res = client_a.post(reverse("documents:archive_policy_create"), data=create_payload)
        assert res.status_code == 200
        assert not ArchivePolicy.objects.filter(code=create_payload["code"]).exists()

        # Edit
        edit_payload = _archival_preservation_policy_payload(
            name=archival_preservation_policy.name,
            code=archival_preservation_policy.code,
            **{fk_field: foreign_obj.pk},
        )
        res_edit = client_a.post(
            reverse("documents:archive_policy_edit", args=[archival_preservation_policy.pk]),
            data=edit_payload,
        )
        assert res_edit.status_code == 200
        archival_preservation_policy.refresh_from_db()
        assert getattr(archival_preservation_policy, f"{fk_field}_id") != foreign_obj.pk

    @pytest.mark.parametrize(
        "fk_field",
        [
            "document",
            "version",
            "policy",
            "storage_volume",
            "original_folder",
            "record_declaration",
            "core_data_archive",
            "encryption_key",
        ],
    )
    def test_archival_preservation_package_create_and_edit_reject_foreign_fks(
        self,
        client_a,
        tenant_b,
        admin_b,
        document,
        archival_preservation_package,
        archival_preservation_tenant_b_bundle,
        fk_field,
    ):
        bundle = archival_preservation_tenant_b_bundle
        foreign_objs = {
            "document": bundle["document"],
            "version": bundle["version"],
            "policy": bundle["policy"],
            "storage_volume": _archival_preservation_make_volume(tenant_b, "VOL-BPKG", "Foreign Pkg Vol"),
            "original_folder": _archival_preservation_make_folder(tenant_b, admin_b, "Foreign Pkg Folder", "fp-fold"),
            "record_declaration": _archival_preservation_make_record_declaration(tenant_b, bundle["document"], admin_b),
            "core_data_archive": _archival_preservation_make_data_archive(tenant_b, "Foreign Archive"),
            "encryption_key": _archival_preservation_make_encryption_key(tenant_b, "Foreign Key"),
        }
        foreign_obj = foreign_objs[fk_field]

        create_payload = _archival_preservation_package_payload(
            document,
            title=f"Inject Pkg {fk_field}",
            **{fk_field: foreign_obj.pk},
        )
        res = client_a.post(reverse("documents:archival_package_create"), data=create_payload)
        assert res.status_code == 200
        assert not ArchivalPackage.objects.filter(title=create_payload["title"]).exists()

        edit_payload = _archival_preservation_package_payload(
            document,
            title=archival_preservation_package.title,
            **{fk_field: foreign_obj.pk},
        )
        res_edit = client_a.post(
            reverse("documents:archival_package_edit", args=[archival_preservation_package.pk]),
            data=edit_payload,
        )
        assert res_edit.status_code == 200
        archival_preservation_package.refresh_from_db()
        assert getattr(archival_preservation_package, f"{fk_field}_id") != foreign_obj.pk

    @pytest.mark.parametrize(
        "fk_field",
        ["document", "source_version", "target_version", "archival_package", "policy"],
    )
    def test_archival_preservation_migration_create_and_edit_reject_foreign_fks(
        self,
        client_a,
        document,
        document_version,
        archival_preservation_migration_job,
        archival_preservation_tenant_b_bundle,
        fk_field,
    ):
        bundle = archival_preservation_tenant_b_bundle
        foreign_objs = {
            "document": bundle["document"],
            "source_version": bundle["version"],
            "target_version": bundle["version"],
            "archival_package": bundle["package"],
            "policy": bundle["policy"],
        }
        foreign_obj = foreign_objs[fk_field]
        count_before = FormatMigrationJob.objects.count()

        create_payload = _archival_preservation_migration_payload(
            document, document_version, **{fk_field: foreign_obj.pk}
        )
        res = client_a.post(reverse("documents:format_migration_job_create"), data=create_payload)
        assert res.status_code == 200
        assert FormatMigrationJob.objects.count() == count_before

        edit_payload = _archival_preservation_migration_payload(
            document, document_version, **{fk_field: foreign_obj.pk}
        )
        res_edit = client_a.post(
            reverse("documents:format_migration_job_edit", args=[archival_preservation_migration_job.pk]),
            data=edit_payload,
        )
        assert res_edit.status_code == 200
        archival_preservation_migration_job.refresh_from_db()
        assert getattr(archival_preservation_migration_job, f"{fk_field}_id") != foreign_obj.pk

    @pytest.mark.parametrize(
        "fk_field",
        ["archival_package", "document", "target_volume", "recipient_party", "core_restore_record"],
    )
    def test_archival_preservation_retrieval_create_and_edit_reject_foreign_fks(
        self,
        client_a,
        tenant_b,
        document,
        archival_preservation_package,
        archival_preservation_retrieval_request,
        archival_preservation_tenant_b_bundle,
        fk_field,
    ):
        bundle = archival_preservation_tenant_b_bundle
        foreign_objs = {
            "archival_package": bundle["package"],
            "document": bundle["document"],
            "target_volume": _archival_preservation_make_volume(tenant_b, "VOL-BRET", "Foreign Ret Vol"),
            "recipient_party": _archival_preservation_make_party(tenant_b, "Foreign Party"),
            "core_restore_record": _archival_preservation_make_restore_record(tenant_b, "Foreign Restore"),
        }
        foreign_obj = foreign_objs[fk_field]

        create_payload = _archival_preservation_retrieval_payload(
            archival_preservation_package,
            document,
            title=f"Inject Ret {fk_field}",
            **{fk_field: foreign_obj.pk},
        )
        res = client_a.post(reverse("documents:archive_retrieval_request_create"), data=create_payload)
        assert res.status_code == 200
        assert not ArchiveRetrievalRequest.objects.filter(title=create_payload["title"]).exists()

        edit_payload = _archival_preservation_retrieval_payload(
            archival_preservation_package,
            document,
            title=archival_preservation_retrieval_request.title,
            **{fk_field: foreign_obj.pk},
        )
        res_edit = client_a.post(
            reverse(
                "documents:archive_retrieval_request_edit",
                args=[archival_preservation_retrieval_request.pk],
            ),
            data=edit_payload,
        )
        assert res_edit.status_code == 200
        archival_preservation_retrieval_request.refresh_from_db()
        assert getattr(archival_preservation_retrieval_request, f"{fk_field}_id") != foreign_obj.pk

    def test_archival_preservation_mass_assignment_system_fields_ignored(
        self,
        client_a,
        tenant_a,
        tenant_b,
        admin_user,
        admin_b,
        document,
        document_version,
        archival_preservation_package,
    ):
        # Policy
        pol_res = client_a.post(
            reverse("documents:archive_policy_create"),
            data=_archival_preservation_policy_payload(
                code="ARCH-MASS-1",
                tenant=tenant_b.pk,
                owner=admin_b.pk,
                number="DARC-FORGED-99",
            ),
        )
        assert pol_res.status_code == 302
        pol = ArchivePolicy.objects.get(code="ARCH-MASS-1")
        assert pol.tenant_id == tenant_a.pk
        assert pol.owner_id == admin_user.pk
        assert pol.number != "DARC-FORGED-99"

        # Package (I13 + I4 + system fields)
        pkg_res = client_a.post(
            reverse("documents:archival_package_create"),
            data=_archival_preservation_package_payload(
                document,
                title="Mass Assign AIP",
                tenant=tenant_b.pk,
                archived_by=admin_b.pk,
                oais_status="preserved_aip",
                fixity_status="valid",
                is_worm_locked=True,
                vault_lock_state="locked_immutable",
                anchor_status="anchored",
                anchor_method="rfc_3161_tsa",
                anchor_reference="forged-ref",
            ),
        )
        assert pkg_res.status_code == 302
        pkg = ArchivalPackage.objects.get(title="Mass Assign AIP")
        assert pkg.tenant_id == tenant_a.pk
        assert pkg.archived_by_id == admin_user.pk
        assert pkg.oais_status == "validating"
        assert pkg.fixity_status == "unverified"
        assert pkg.is_worm_locked is False
        assert pkg.vault_lock_state == "unlocked"
        assert pkg.anchor_status == "not_anchored"
        assert pkg.anchor_method == "none"
        assert pkg.anchor_reference == ""

        # Migration Job
        mig_res = client_a.post(
            reverse("documents:format_migration_job_create"),
            data=_archival_preservation_migration_payload(
                document,
                document_version,
                notes="mass-assign-marker",
                tenant=tenant_b.pk,
                requested_by=admin_b.pk,
                job_status="completed",
                premis_event_recorded=True,
            ),
        )
        assert mig_res.status_code == 302
        mig = FormatMigrationJob.objects.get(notes="mass-assign-marker")
        assert mig.tenant_id == tenant_a.pk
        assert mig.requested_by_id == admin_user.pk
        assert mig.job_status == "queued"
        assert mig.premis_event_recorded is False

        # Retrieval Request
        ret_res = client_a.post(
            reverse("documents:archive_retrieval_request_create"),
            data=_archival_preservation_retrieval_payload(
                archival_preservation_package,
                document,
                title="Mass Assign Retrieval",
                tenant=tenant_b.pk,
                requested_by=admin_b.pk,
                status="approved",
                is_grant_active=True,
                passcode_hash="forged-hash",
                legal_hold_checked=True,
            ),
        )
        assert ret_res.status_code == 302
        ret = ArchiveRetrievalRequest.objects.get(title="Mass Assign Retrieval")
        assert ret.tenant_id == tenant_a.pk
        assert ret.requested_by_id == admin_user.pk
        assert ret.status == "requested"
        assert ret.is_grant_active is False
        assert ret.passcode_hash == ""
        assert ret.legal_hold_checked is False


# ---------------------------------------------------------------------------
# 4. Non-admin RBAC (member_client -> 403)
# ---------------------------------------------------------------------------


class TestArchivalPreservationRBAC:
    @pytest.mark.parametrize("url_name,method,target_kind", _ARCHIVAL_PRESERVATION_ADMIN_ONLY_ROUTES)
    def test_archival_preservation_member_403_on_all_tenant_admin_routes(
        self,
        member_client,
        archival_preservation_policy,
        archival_preservation_package,
        archival_preservation_retrieval_request,
        url_name,
        method,
        target_kind,
    ):
        objects = {
            "policy": archival_preservation_policy,
            "package": archival_preservation_package,
            "retrieval": archival_preservation_retrieval_request,
        }
        url = _archival_preservation_resolve_url(url_name, target_kind, objects)
        res = (
            member_client.get(url)
            if method == "GET"
            else member_client.post(url, data={"anchor_method": "internal_chain_hash"})
        )
        assert res.status_code == 403
        archival_preservation_policy.refresh_from_db()
        archival_preservation_package.refresh_from_db()
        archival_preservation_retrieval_request.refresh_from_db()
        assert archival_preservation_package.vault_lock_state == "unlocked"
        assert archival_preservation_package.anchor_status == "not_anchored"
        assert archival_preservation_retrieval_request.status == "requested"

    def test_archival_preservation_member_403_edit_delete_governance_and_compliance_packages(
        self,
        member_client,
        tenant_a,
        admin_user,
        document,
        archival_preservation_package,
        archival_preservation_locked_package,
    ):
        # Governance unlocked
        assert archival_preservation_package.worm_mode == "governance"
        for pkg in (archival_preservation_package, archival_preservation_locked_package):
            assert member_client.get(
                reverse("documents:archival_package_edit", args=[pkg.pk])
            ).status_code == 403
            assert member_client.post(
                reverse("documents:archival_package_edit", args=[pkg.pk]),
                data=_archival_preservation_package_payload(document, title="Tampered"),
            ).status_code == 403
            assert member_client.post(
                reverse("documents:archival_package_delete", args=[pkg.pk])
            ).status_code == 403
            assert ArchivalPackage.objects.filter(pk=pkg.pk).exists()

        # Governance locked
        gov_locked = _archival_preservation_make_package(
            tenant_a, admin_user, document, title="Gov Locked AIP", worm_mode="governance"
        )
        gov_locked.advance_vault_lock(admin_user)
        gov_locked.advance_vault_lock(admin_user)
        assert member_client.post(
            reverse("documents:archival_package_edit", args=[gov_locked.pk]),
            data=_archival_preservation_package_payload(document, title="Tampered Gov"),
        ).status_code == 403
        assert member_client.post(
            reverse("documents:archival_package_delete", args=[gov_locked.pk])
        ).status_code == 403

    def test_archival_preservation_member_can_edit_and_delete_non_worm_package(
        self, member_client, tenant_a, member_user, document
    ):
        pkg = _archival_preservation_make_package(
            tenant_a, member_user, document, title="Member Standard Pkg", worm_mode="none"
        )
        res = member_client.post(
            reverse("documents:archival_package_edit", args=[pkg.pk]),
            data=_archival_preservation_package_payload(document, title="Member Updated Pkg"),
        )
        assert res.status_code == 302
        pkg.refresh_from_db()
        assert pkg.title == "Member Updated Pkg"
        del_res = member_client.post(reverse("documents:archival_package_delete", args=[pkg.pk]))
        assert del_res.status_code == 302
        assert not ArchivalPackage.objects.filter(pk=pkg.pk).exists()

    def test_archival_preservation_member_403_edit_delete_other_users_or_terminal_retrieval(
        self,
        member_client,
        client_a,
        tenant_a,
        member_user,
        archival_preservation_package,
        archival_preservation_retrieval_request,
    ):
        # Another user's requested retrieval -> 403
        other = archival_preservation_retrieval_request
        assert member_client.get(
            reverse("documents:archive_retrieval_request_edit", args=[other.pk])
        ).status_code == 403
        assert member_client.post(
            reverse("documents:archive_retrieval_request_edit", args=[other.pk]),
            data=_archival_preservation_retrieval_payload(
                archival_preservation_package, other.document, title="Hijacked"
            ),
        ).status_code == 403
        assert member_client.post(
            reverse("documents:archive_retrieval_request_delete", args=[other.pk])
        ).status_code == 403
        assert ArchiveRetrievalRequest.objects.filter(pk=other.pk).exists()

        # Member's own requests in non-mutable statuses -> 403 (and admin too!)
        for status in ("approved", "ready", "rejected", "revoked"):
            own = _archival_preservation_make_retrieval(
                tenant_a,
                member_user,
                archival_preservation_package,
                title=f"Own {status}",
                status=status,
            )
            for client in (member_client, client_a):
                assert client.get(
                    reverse("documents:archive_retrieval_request_edit", args=[own.pk])
                ).status_code == 403
                assert client.post(
                    reverse("documents:archive_retrieval_request_edit", args=[own.pk]),
                    data=_archival_preservation_retrieval_payload(
                        archival_preservation_package, own.document, title="Tampered"
                    ),
                ).status_code == 403
                assert client.post(
                    reverse("documents:archive_retrieval_request_delete", args=[own.pk])
                ).status_code == 403
            assert ArchiveRetrievalRequest.objects.filter(pk=own.pk).exists()

    def test_archival_preservation_member_403_edit_delete_other_users_or_terminal_migration(
        self,
        member_client,
        client_a,
        tenant_a,
        member_user,
        document,
        document_version,
        archival_preservation_migration_job,
    ):
        # Another user's queued job -> 403
        other = archival_preservation_migration_job
        assert member_client.get(
            reverse("documents:format_migration_job_edit", args=[other.pk])
        ).status_code == 403
        assert member_client.post(
            reverse("documents:format_migration_job_edit", args=[other.pk]),
            data=_archival_preservation_migration_payload(document, document_version, notes="Hijacked"),
        ).status_code == 403
        assert member_client.post(
            reverse("documents:format_migration_job_delete", args=[other.pk])
        ).status_code == 403
        assert FormatMigrationJob.objects.filter(pk=other.pk).exists()

        # Member's own jobs in terminal statuses -> 403 (and admin too!)
        for status in ("completed", "completed_with_warnings", "failed", "cancelled"):
            own = _archival_preservation_make_migration(
                tenant_a, member_user, document, document_version, job_status=status
            )
            for client in (member_client, client_a):
                assert client.get(
                    reverse("documents:format_migration_job_edit", args=[own.pk])
                ).status_code == 403
                assert client.post(
                    reverse("documents:format_migration_job_edit", args=[own.pk]),
                    data=_archival_preservation_migration_payload(
                        document, document_version, notes="Tampered"
                    ),
                ).status_code == 403
                assert client.post(
                    reverse("documents:format_migration_job_delete", args=[own.pk])
                ).status_code == 403
            assert FormatMigrationJob.objects.filter(pk=own.pk).exists()

    def test_archival_preservation_member_complete_skips_premis_on_compliance_locked_package(
        self,
        member_client,
        tenant_a,
        member_user,
        document,
        document_version,
        archival_preservation_locked_package,
    ):
        premis_before = list(archival_preservation_locked_package.premis_events_json or [])
        job = _archival_preservation_make_migration(
            tenant_a,
            member_user,
            document,
            document_version,
            archival_package=archival_preservation_locked_package,
        )
        res = member_client.post(
            reverse("documents:format_migration_job_complete", args=[job.pk]),
            data={"validation_status": "passed"},
        )
        assert res.status_code == 302
        job.refresh_from_db()
        archival_preservation_locked_package.refresh_from_db()
        assert job.premis_event_recorded is False
        assert archival_preservation_locked_package.premis_events_json == premis_before


# ---------------------------------------------------------------------------
# 5. WORM compliance, Legal Hold, Admin deletion & Anchoring guards
# ---------------------------------------------------------------------------


class TestArchivalPreservationWormAndLegalHold:
    def test_archival_preservation_delete_refuses_compliance_locked_package(
        self, client_a, archival_preservation_locked_package
    ):
        res = client_a.post(
            reverse("documents:archival_package_delete", args=[archival_preservation_locked_package.pk]),
            follow=True,
        )
        assert res.status_code == 200
        assert ArchivalPackage.objects.filter(pk=archival_preservation_locked_package.pk).exists()
        msgs = [str(m) for m in get_messages(res.wsgi_request)]
        assert any("compliance-locked" in m.lower() for m in msgs)

    def test_archival_preservation_delete_refuses_active_legal_hold_until_released(
        self, client_a, tenant_a, admin_user
    ):
        doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Held Doc")
        pkg = _archival_preservation_make_package(
            tenant_a, admin_user, doc, title="Held Unlocked Pkg", worm_mode="none"
        )
        hold = _archival_preservation_make_legal_hold(tenant_a, doc, admin_user, matter_number="MAT-DEL-1")

        res = client_a.post(reverse("documents:archival_package_delete", args=[pkg.pk]), follow=True)
        assert res.status_code == 200
        assert ArchivalPackage.objects.filter(pk=pkg.pk).exists()
        assert any("legal hold" in str(m).lower() for m in get_messages(res.wsgi_request))

        hold.release_hold(admin_user, "Hold lifted after audit.")
        res_ok = client_a.post(reverse("documents:archival_package_delete", args=[pkg.pk]))
        assert res_ok.status_code == 302
        assert not ArchivalPackage.objects.filter(pk=pkg.pk).exists()

    def test_archival_preservation_admin_disables_delete_selected_and_blocks_locked_or_held(
        self, tenant_a, admin_user, archival_preservation_locked_package
    ):
        su = _archival_preservation_make_superuser(tenant_a)
        su_client = Client()
        su_client.force_login(su)

        changelist_url = reverse("admin:documents_archivalpackage_changelist")
        res = su_client.get(changelist_url)
        assert res.status_code == 200
        assert 'value="delete_selected"' not in _archival_preservation_read_body(res)

        rf = RequestFactory()
        req = rf.get(changelist_url)
        req.user = su
        pkg_admin = django_admin.site._registry[ArchivalPackage]
        assert "delete_selected" not in pkg_admin.get_actions(req)

        # delete_model blocks compliance-locked package
        with pytest.raises(ValidationError):
            pkg_admin.delete_model(req, archival_preservation_locked_package)
        assert ArchivalPackage.objects.filter(pk=archival_preservation_locked_package.pk).exists()

        # delete_model blocks active legal-hold package
        doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Admin Held Doc")
        held_pkg = _archival_preservation_make_package(tenant_a, admin_user, doc, title="Admin Held Pkg")
        _archival_preservation_make_legal_hold(tenant_a, doc, admin_user, matter_number="MAT-ADM-1")
        with pytest.raises(ValidationError):
            pkg_admin.delete_model(req, held_pkg)
        assert ArchivalPackage.objects.filter(pk=held_pkg.pk).exists()

    def test_archival_preservation_repointing_document_under_legal_hold_blocked(
        self, client_a, tenant_a, admin_user
    ):
        doc_held = _archival_preservation_make_doc(tenant_a, admin_user, title="Original Held Doc")
        doc_clean = _archival_preservation_make_doc(tenant_a, admin_user, title="Clean Target Doc")
        pkg = _archival_preservation_make_package(tenant_a, admin_user, doc_held, title="Repoint Target")
        _archival_preservation_make_legal_hold(tenant_a, doc_held, admin_user, matter_number="MAT-RPT-1")

        # Model clean + save
        pkg.document = doc_clean
        with pytest.raises(ValidationError) as exc_clean:
            pkg.clean()
        assert "document" in exc_clean.value.message_dict

        with pytest.raises(ValidationError) as exc_save:
            pkg.save()
        assert "document" in exc_save.value.message_dict

        # View POST
        res = client_a.post(
            reverse("documents:archival_package_edit", args=[pkg.pk]),
            data=_archival_preservation_package_payload(doc_clean, title="Repoint Attempt"),
            follow=True,
        )
        assert res.status_code == 200
        pkg.refresh_from_db()
        assert pkg.document_id == doc_held.pk

    def test_archival_preservation_repointing_document_with_linked_children_blocked(
        self, tenant_a, admin_user, archival_preservation_package, archival_preservation_retrieval_request
    ):
        other_doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Other Doc")
        archival_preservation_package.document = other_doc
        with pytest.raises(ValidationError) as exc:
            archival_preservation_package.save()
        assert "document" in exc.value.message_dict

    @pytest.mark.parametrize("target_status", ["destroyed", "expired"])
    def test_archival_preservation_save_blocks_destroyed_or_expired_under_legal_hold(
        self, tenant_a, admin_user, target_status
    ):
        doc = _archival_preservation_make_doc(tenant_a, admin_user, title=f"Hold {target_status}")
        pkg = _archival_preservation_make_package(tenant_a, admin_user, doc, worm_mode="none")
        _archival_preservation_make_legal_hold(tenant_a, doc, admin_user, matter_number=f"MAT-{target_status}")

        pkg.oais_status = target_status
        with pytest.raises(ValidationError) as exc_full:
            pkg.save()
        assert "oais_status" in exc_full.value.message_dict

        with pytest.raises(ValidationError) as exc_partial:
            pkg.save(update_fields=["oais_status"])
        assert "oais_status" in exc_partial.value.message_dict

        pkg.refresh_from_db()
        assert pkg.oais_status == "preserved_aip"

    def test_archival_preservation_compliance_lock_immutability_in_save(
        self, archival_preservation_locked_package
    ):
        pkg = archival_preservation_locked_package
        orig_retain = pkg.worm_retain_until

        for field, bad_val in [
            ("worm_mode", "governance"),
            ("vault_lock_state", "unlocked"),
            ("worm_retain_until", orig_retain - timedelta(days=1)),
            ("expected_checksum", "0" * 64),
            ("checksum_algorithm", "sha512"),
            ("oais_status", "destroyed"),
            ("oais_status", "expired"),
        ]:
            setattr(pkg, field, bad_val)
            with pytest.raises(ValidationError):
                pkg.save(update_fields=[field])
            pkg.refresh_from_db()

    def test_archival_preservation_anchor_refuses_reanchor_and_compliance_locked(
        self, client_a, archival_preservation_package, archival_preservation_locked_package
    ):
        # Invalid method rejected
        res_bad = client_a.post(
            reverse("documents:archival_package_anchor", args=[archival_preservation_package.pk]),
            data={"anchor_method": "none"},
            follow=True,
        )
        assert res_bad.status_code == 200
        archival_preservation_package.refresh_from_db()
        assert archival_preservation_package.anchor_status == "not_anchored"

        # First internal anchor succeeds
        res1 = client_a.post(
            reverse("documents:archival_package_anchor", args=[archival_preservation_package.pk]),
            data={"anchor_method": "internal_chain_hash"},
        )
        assert res1.status_code == 302
        archival_preservation_package.refresh_from_db()
        first_root = archival_preservation_package.anchor_merkle_root
        first_ts = archival_preservation_package.anchored_at
        assert archival_preservation_package.anchor_status == "anchored"

        # Second anchor refused (I4)
        res2 = client_a.post(
            reverse("documents:archival_package_anchor", args=[archival_preservation_package.pk]),
            data={"anchor_method": "rfc_3161_tsa"},
            follow=True,
        )
        assert res2.status_code == 200
        archival_preservation_package.refresh_from_db()
        assert archival_preservation_package.anchor_method == "internal_chain_hash"
        assert archival_preservation_package.anchor_merkle_root == first_root
        assert archival_preservation_package.anchored_at == first_ts
        assert any("already anchored" in str(m).lower() for m in get_messages(res2.wsgi_request))

        # Compliance-locked package cannot be anchored (I4)
        res_locked = client_a.post(
            reverse("documents:archival_package_anchor", args=[archival_preservation_locked_package.pk]),
            data={"anchor_method": "internal_chain_hash"},
            follow=True,
        )
        assert res_locked.status_code == 200
        archival_preservation_locked_package.refresh_from_db()
        assert archival_preservation_locked_package.anchor_status == "not_anchored"
        assert any("compliance-locked" in str(m).lower() for m in get_messages(res_locked.wsgi_request))


# ---------------------------------------------------------------------------
# 6. Public grant_view security, lockout, audit attribution, headers, reveal
# ---------------------------------------------------------------------------


class TestArchivalPreservationGrantViewSecurity:
    def _archival_preservation_leak_markers(self, req):
        return [
            req.document.title,
            req.document.number,
            req.archival_package.title,
            req.archival_package.number,
            req.title,
            req.number,
            req.tenant.name,
            req.business_justification,
        ]

    def test_archival_preservation_grant_invalid_token_returns_404(self):
        anon = Client()
        res = anon.get(
            reverse("documents:archive_retrieval_request_grant_view", args=["invalid-token-xyz"])
        )
        assert res.status_code == 404

    @pytest.mark.parametrize(
        "scenario",
        ["expired", "revoked", "exhausted", "rejected", "requested", "quarantined", "destroyed"],
    )
    def test_archival_preservation_grant_unusable_states_return_403_zero_leakage(
        self, archival_preservation_grant_request, scenario
    ):
        req = archival_preservation_grant_request
        raw_passcode = req._raw_passcode
        if scenario == "expired":
            req.grant_expires_at = timezone.now() - timedelta(minutes=1)
            req.save(update_fields=["grant_expires_at"])
        elif scenario == "revoked":
            req.revoked_at = timezone.now()
            req.is_grant_active = False
            req.save(update_fields=["revoked_at", "is_grant_active"])
        elif scenario == "exhausted":
            req.download_count = req.max_downloads
            req.save(update_fields=["download_count"])
        elif scenario == "rejected":
            req.status = "rejected"
            req.is_grant_active = True
            req.save(update_fields=["status", "is_grant_active"])
        elif scenario == "requested":
            req.status = "requested"
            req.is_grant_active = True
            req.save(update_fields=["status", "is_grant_active"])
        elif scenario in ("quarantined", "destroyed"):
            req.archival_package.oais_status = scenario
            req.archival_package.save(update_fields=["oais_status"])

        anon = Client()
        url = reverse("documents:archive_retrieval_request_grant_view", args=[req.access_token])
        markers = self._archival_preservation_leak_markers(req)

        for res in (anon.get(url), anon.post(url, data={"passcode": raw_passcode})):
            assert res.status_code == 403
            _archival_preservation_assert_sensitive_headers(res)
            body = _archival_preservation_read_body(res)
            assert raw_passcode not in body
            for marker in markers:
                assert marker not in body, f"Leaked {marker!r} on {scenario} grant"

    def test_archival_preservation_reject_deactivates_active_grant(
        self, client_a, archival_preservation_grant_request
    ):
        req = archival_preservation_grant_request
        # Put back to approved with active grant (eligible for reject)
        req.status = "approved"
        req.save(update_fields=["status"])
        assert req.is_grant_usable is True

        res = client_a.post(
            reverse("documents:archive_retrieval_request_reject", args=[req.pk]),
            data={"rejection_reason": "Compliance stop."},
        )
        assert res.status_code == 302
        req.refresh_from_db()
        assert req.status == "rejected"
        assert req.is_grant_active is False
        assert req.revoked_at is not None
        assert req.is_grant_usable is False

        anon = Client()
        grant_res = anon.get(
            reverse("documents:archive_retrieval_request_grant_view", args=[req.access_token])
        )
        assert grant_res.status_code == 403

    def test_archival_preservation_revoke_grant_no_op_when_inactive(
        self, client_a, archival_preservation_retrieval_request
    ):
        req = archival_preservation_retrieval_request
        assert req.status == "requested"
        res = client_a.post(
            reverse("documents:archive_retrieval_request_revoke_grant", args=[req.pk]),
            follow=True,
        )
        assert res.status_code == 200
        req.refresh_from_db()
        assert req.status == "requested"
        assert req.revoked_at is None

    def test_archival_preservation_wrong_passcode_403_zero_leakage_and_audit(
        self, archival_preservation_grant_request, archival_preservation_clear_cache
    ):
        req = archival_preservation_grant_request
        anon = Client()
        url = reverse("documents:archive_retrieval_request_grant_view", args=[req.access_token])
        res = anon.post(url, data={"passcode": "WrongPass999!"}, HTTP_REMOTE_ADDR="10.0.0.5")
        assert res.status_code == 403
        _archival_preservation_assert_sensitive_headers(res)
        body = _archival_preservation_read_body(res)
        for marker in self._archival_preservation_leak_markers(req):
            assert marker not in body, f"Wrong passcode leaked {marker!r}"

        entry = DocumentAuditTrail.objects.filter(
            tenant=req.tenant,
            action_type="archive_access_granted",
            failure_reason="invalid_passcode",
        ).order_by("-pk").first()
        assert entry is not None
        assert entry.is_success is False
        assert entry.actor is None
        assert entry.actor_email_snapshot == req.recipient_email

    def test_archival_preservation_5_wrong_passcodes_triggers_429_lockout(
        self, archival_preservation_grant_request, archival_preservation_clear_cache
    ):
        req = archival_preservation_grant_request
        url = reverse("documents:archive_retrieval_request_grant_view", args=[req.access_token])
        anon = Client()
        for i in range(5):
            r = anon.post(url, data={"passcode": f"BadPass-{i}!"}, REMOTE_ADDR="192.0.2.10")
            assert r.status_code == 403

        # 6th attempt even with VALID passcode -> 429 lockout
        locked_res = anon.post(url, data={"passcode": req._raw_passcode}, REMOTE_ADDR="192.0.2.10")
        assert locked_res.status_code == 429
        _archival_preservation_assert_sensitive_headers(locked_res)
        assert req.document.title not in _archival_preservation_read_body(locked_res)

        # Different IP also locked out via token counter
        other_ip_res = anon.post(url, data={"passcode": req._raw_passcode}, REMOTE_ADDR="198.51.100.42")
        assert other_ip_res.status_code == 429

        lock_audit = DocumentAuditTrail.objects.filter(
            tenant=req.tenant,
            action_type="archive_access_granted",
            failure_reason="rate_limited",
        ).order_by("-pk").first()
        assert lock_audit is not None
        assert lock_audit.is_success is False
        assert lock_audit.actor is None

        req.refresh_from_db()
        assert req.download_count == 0

    def test_archival_preservation_authenticated_grant_unlock_attributes_actor_none(
        self, client_a, client_b, archival_preservation_grant_request, archival_preservation_clear_cache
    ):
        req = archival_preservation_grant_request
        url = reverse("documents:archive_retrieval_request_grant_view", args=[req.access_token])

        for auth_client in (client_a, client_b):
            before_ids = set(DocumentAuditTrail.objects.values_list("pk", flat=True))
            res = auth_client.post(url, data={"passcode": req._raw_passcode})
            assert res.status_code == 200
            _archival_preservation_assert_sensitive_headers(res)
            body = _archival_preservation_read_body(res)
            assert req.archival_package.number in body
            assert "Metadata Only" in body
            new_entries = list(
                DocumentAuditTrail.objects.exclude(pk__in=before_ids).filter(
                    action_type="archive_access_granted"
                )
            )
            assert len(new_entries) == 1
            assert new_entries[0].actor is None
            assert new_entries[0].is_success is True
            assert new_entries[0].tenant_id == req.tenant_id

    def test_archival_preservation_pop_once_reveal_bound_to_user_and_tenant(
        self,
        client_a,
        member_client,
        client_b,
        tenant_a,
        tenant_b,
        admin_user,
        member_user,
        admin_b,
        archival_preservation_retrieval_request,
    ):
        req = archival_preservation_retrieval_request
        req.status = "approved"
        req.save(update_fields=["status"])

        raw_pass = "UltraSecretPasscode99!"
        issue_res = client_a.post(
            reverse("documents:archive_retrieval_request_issue_grant", args=[req.pk]),
            data={"grant_passcode": raw_pass, "duration_hours": 24, "max_downloads": 3},
        )
        assert issue_res.status_code == 302
        # Never stored in messages framework (L25)
        msgs = [str(m) for m in get_messages(issue_res.wsgi_request)]
        assert all(raw_pass not in m for m in msgs)

        req.refresh_from_db()
        assert raw_pass not in req.passcode_hash
        assert req.access_token not in " ".join(msgs)

        # First GET reveals once with sensitive headers
        detail_url = reverse("documents:archive_retrieval_request_detail", args=[req.pk])
        first_res = client_a.get(detail_url)
        assert first_res.status_code == 200
        _archival_preservation_assert_sensitive_headers(first_res)
        first_body = _archival_preservation_read_body(first_res)
        assert raw_pass in first_body
        assert req.access_token in first_body

        # Second GET clears reveal
        second_res = client_a.get(detail_url)
        assert second_res.status_code == 200
        second_body = _archival_preservation_read_body(second_res)
        assert raw_pass not in second_body
        assert req.access_token not in second_body

        # Mismatched user_id -> not revealed & key popped
        sess = client_a.session
        sess[REVEAL_SESSION_KEY] = {
            "pk": req.pk,
            "user_id": member_user.id,
            "tenant_id": tenant_a.id,
            "token": req.access_token,
            "passcode": raw_pass,
        }
        sess.save()
        wrong_user_res = client_a.get(detail_url)
        assert wrong_user_res.status_code == 200
        assert raw_pass not in _archival_preservation_read_body(wrong_user_res)
        assert REVEAL_SESSION_KEY not in client_a.session

        # Mismatched tenant_id -> not revealed & key popped
        sess = client_a.session
        sess[REVEAL_SESSION_KEY] = {
            "pk": req.pk,
            "user_id": admin_user.id,
            "tenant_id": tenant_b.id,
            "token": req.access_token,
            "passcode": raw_pass,
        }
        sess.save()
        wrong_tenant_res = client_a.get(detail_url)
        assert wrong_tenant_res.status_code == 200
        assert raw_pass not in _archival_preservation_read_body(wrong_tenant_res)
        assert REVEAL_SESSION_KEY not in client_a.session

        # Mismatched pk -> not revealed & key popped
        sess = client_a.session
        sess[REVEAL_SESSION_KEY] = {
            "pk": req.pk + 9999,
            "user_id": admin_user.id,
            "tenant_id": tenant_a.id,
            "token": req.access_token,
            "passcode": raw_pass,
        }
        sess.save()
        wrong_pk_res = client_a.get(detail_url)
        assert wrong_pk_res.status_code == 200
        assert raw_pass not in _archival_preservation_read_body(wrong_pk_res)
        assert REVEAL_SESSION_KEY not in client_a.session

    def test_archival_preservation_export_manifest_sensitive_headers_and_no_passcode_hash(
        self, client_a, tenant_a, archival_preservation_package, archival_preservation_grant_request
    ):
        req = archival_preservation_grant_request
        ph = req.passcode_hash
        assert ph and ph != req._raw_passcode

        # Manifest export headers + no passcode_hash
        man_res = client_a.get(
            reverse("documents:archival_package_export_manifest", args=[archival_preservation_package.pk])
        )
        assert man_res.status_code == 200
        _archival_preservation_assert_sensitive_headers(man_res)
        man_body = _archival_preservation_read_body(man_res)
        assert ph not in man_body
        assert "passcode_hash" not in man_body
        parsed = json.loads(man_body)
        assert parsed["package_number"] == archival_preservation_package.number

        # All HTML surfaces never leak passcode_hash
        anon = Client()
        grant_url = reverse("documents:archive_retrieval_request_grant_view", args=[req.access_token])
        responses = [
            client_a.get(reverse("documents:archive_retrieval_request_list")),
            client_a.get(reverse("documents:archive_retrieval_request_detail", args=[req.pk])),
            client_a.get(reverse("documents:archival_dashboard")),
            client_a.get(reverse("documents:archival_package_detail", args=[archival_preservation_package.pk])),
            anon.get(grant_url),
            anon.post(grant_url, data={"passcode": "wrong"}),
            anon.post(grant_url, data={"passcode": req._raw_passcode}),
        ]
        for res in responses:
            body = _archival_preservation_read_body(res)
            assert ph not in body
            assert "passcode_hash" not in body

        # Django admin excludes passcode_hash and access_token
        su = _archival_preservation_make_superuser(tenant_a)
        su_client = Client()
        su_client.force_login(su)
        ret_admin = django_admin.site._registry[ArchiveRetrievalRequest]
        assert "passcode_hash" in ret_admin.exclude
        assert "access_token" in ret_admin.exclude
        for admin_url in (
            reverse("admin:documents_archiveretrievalrequest_changelist"),
            reverse("admin:documents_archiveretrievalrequest_change", args=[req.pk]),
        ):
            a_res = su_client.get(admin_url)
            assert a_res.status_code == 200
            a_body = _archival_preservation_read_body(a_res)
            assert ph not in a_body
            assert req.access_token not in a_body

    def test_archival_preservation_grant_toctou_race_rejected_cleanly(
        self, archival_preservation_grant_request, archival_preservation_clear_cache
    ):
        req = archival_preservation_grant_request
        url = reverse("documents:archive_retrieval_request_grant_view", args=[req.access_token])
        orig_check = ArchiveRetrievalRequest.check_passcode

        def _exhaust_during_check(self, raw_passcode):
            res = orig_check(self, raw_passcode)
            ArchiveRetrievalRequest.objects.filter(pk=self.pk).update(download_count=self.max_downloads)
            return res

        anon = Client()
        with patch.object(ArchiveRetrievalRequest, "check_passcode", _exhaust_during_check):
            resp = anon.post(url, data={"passcode": req._raw_passcode})
        assert resp.status_code == 403
        _archival_preservation_assert_sensitive_headers(resp)
        assert req.document.title not in _archival_preservation_read_body(resp)
        req.refresh_from_db()
        assert req.download_count == req.max_downloads


# ---------------------------------------------------------------------------
# 7. XSS escaping, Content-Disposition sanitization & Audit UA truncation
# ---------------------------------------------------------------------------


class TestArchivalPreservationXSSEscapingAndAudit:
    def test_archival_preservation_xss_escaped_across_entities_and_search_q(
        self, client_a, tenant_a, admin_user, document, document_version
    ):
        pol = ArchivePolicy.objects.create(
            tenant=tenant_a,
            name=_XSS_PAYLOAD,
            code="ARCH-XSS-1",
            description=_XSS_PAYLOAD,
            notes=_XSS_PAYLOAD,
            trigger_type="manual",
            owner=admin_user,
        )
        pkg = _archival_preservation_make_package(
            tenant_a,
            admin_user,
            document,
            title=_XSS_PAYLOAD,
            storage_location=_XSS_PAYLOAD,
            notes=_XSS_PAYLOAD,
        )
        ret = _archival_preservation_make_retrieval(
            tenant_a,
            admin_user,
            pkg,
            title=_XSS_PAYLOAD,
            business_justification=_XSS_PAYLOAD,
            recipient_name=_XSS_PAYLOAD,
            rejection_reason=_XSS_PAYLOAD,
            notes=_XSS_PAYLOAD,
        )

        entity_urls = [
            reverse("documents:archive_policy_list"),
            reverse("documents:archive_policy_detail", args=[pol.pk]),
            reverse("documents:archival_package_list"),
            reverse("documents:archival_package_detail", args=[pkg.pk]),
            reverse("documents:archival_worm_vault"),
            reverse("documents:archival_search"),
            reverse("documents:archival_dashboard"),
            reverse("documents:archive_retrieval_request_list"),
            reverse("documents:archive_retrieval_request_detail", args=[ret.pk]),
        ]
        for url in entity_urls:
            res = client_a.get(url)
            assert res.status_code == 200
            body = _archival_preservation_read_body(res)
            assert _XSS_PAYLOAD not in body, f"Unescaped XSS payload on {url}"
            assert _XSS_ESCAPED in body, f"Expected escaped payload on {url}"

        search_urls = [
            reverse("documents:archive_policy_list"),
            reverse("documents:archival_package_list"),
            reverse("documents:format_migration_job_list"),
            reverse("documents:archive_retrieval_request_list"),
            reverse("documents:archival_search"),
            reverse("documents:archival_worm_vault"),
        ]
        for url in search_urls:
            res = client_a.get(url, {"q": _XSS_PAYLOAD})
            assert res.status_code == 200
            body = _archival_preservation_read_body(res)
            assert _XSS_PAYLOAD not in body, f"Unescaped search q XSS on {url}"
            assert _XSS_ESCAPED in body, f"Expected escaped search q on {url}"

    def test_archival_preservation_export_manifest_sanitizes_content_disposition(
        self, client_a, archival_preservation_package
    ):
        pkg = archival_preservation_package
        ArchivalPackage.objects.filter(pk=pkg.pk).update(
            number='DAIP-1"\r\nX-Injected: evil; filename="bad.json'
        )
        res = client_a.get(reverse("documents:archival_package_export_manifest", args=[pkg.pk]))
        assert res.status_code == 200
        cd = res["Content-Disposition"]
        assert "X-Injected" not in res
        assert "\r" not in cd
        assert "\n" not in cd
        assert cd == 'attachment; filename="DAIP-1X-Injectedevilfilenamebadjson-manifest.json"'

    def test_archival_preservation_audit_trail_written_with_truncated_user_agent(
        self,
        client_a,
        tenant_a,
        document,
        document_version,
        archival_preservation_clear_cache,
    ):
        long_ua = "U" * 500
        # 1. Package create
        res = client_a.post(
            reverse("documents:archival_package_create"),
            data=_archival_preservation_package_payload(document, title="Audit UA Pkg", worm_mode="governance"),
            HTTP_USER_AGENT=long_ua,
        )
        assert res.status_code == 302
        pkg = ArchivalPackage.objects.get(title="Audit UA Pkg")

        # 2. Verify fixity
        assert client_a.post(
            reverse("documents:archival_package_verify_fixity", args=[pkg.pk]),
            HTTP_USER_AGENT=long_ua,
        ).status_code == 302

        # 3. Vault lock step 1 & step 2
        assert client_a.post(
            reverse("documents:archival_package_advance_vault_lock", args=[pkg.pk]),
            HTTP_USER_AGENT=long_ua,
        ).status_code == 302
        assert client_a.post(
            reverse("documents:archival_package_advance_vault_lock", args=[pkg.pk]),
            HTTP_USER_AGENT=long_ua,
        ).status_code == 302

        # 4. Anchor
        assert client_a.post(
            reverse("documents:archival_package_anchor", args=[pkg.pk]),
            data={"anchor_method": "internal_chain_hash"},
            HTTP_USER_AGENT=long_ua,
        ).status_code == 302

        # 5. Export manifest
        assert client_a.get(
            reverse("documents:archival_package_export_manifest", args=[pkg.pk]),
            HTTP_USER_AGENT=long_ua,
        ).status_code == 200

        # 6. Migration complete & cancel
        mig_c = _archival_preservation_make_migration(tenant_a, document.owner, document, document_version, archival_package=pkg)
        assert client_a.post(
            reverse("documents:format_migration_job_complete", args=[mig_c.pk]),
            data={"validation_status": "passed"},
            HTTP_USER_AGENT=long_ua,
        ).status_code == 302
        mig_x = _archival_preservation_make_migration(tenant_a, document.owner, document, document_version, archival_package=pkg)
        assert client_a.post(
            reverse("documents:format_migration_job_cancel", args=[mig_x.pk]),
            HTTP_USER_AGENT=long_ua,
        ).status_code == 302

        # 7. Retrieval create -> approve -> mark_ready -> issue_grant -> grant_view -> revoke_grant
        ret_res = client_a.post(
            reverse("documents:archive_retrieval_request_create"),
            data=_archival_preservation_retrieval_payload(pkg, document, title="Audit UA Ret"),
            HTTP_USER_AGENT=long_ua,
        )
        assert ret_res.status_code == 302
        ret = ArchiveRetrievalRequest.objects.get(title="Audit UA Ret")
        assert client_a.post(
            reverse("documents:archive_retrieval_request_approve", args=[ret.pk]),
            HTTP_USER_AGENT=long_ua,
        ).status_code == 302
        assert client_a.post(
            reverse("documents:archive_retrieval_request_mark_ready", args=[ret.pk]),
            HTTP_USER_AGENT=long_ua,
        ).status_code == 302
        assert client_a.post(
            reverse("documents:archive_retrieval_request_issue_grant", args=[ret.pk]),
            data={"grant_passcode": "ValidAuditPass123!"},
            HTTP_USER_AGENT=long_ua,
        ).status_code == 302
        ret.refresh_from_db()
        anon = Client()
        assert anon.post(
            reverse("documents:archive_retrieval_request_grant_view", args=[ret.access_token]),
            data={"passcode": "ValidAuditPass123!"},
            HTTP_USER_AGENT=long_ua,
        ).status_code == 200
        assert client_a.post(
            reverse("documents:archive_retrieval_request_revoke_grant", args=[ret.pk]),
            HTTP_USER_AGENT=long_ua,
        ).status_code == 302

        # 8. Retrieval reject
        ret2 = _archival_preservation_make_retrieval(tenant_a, document.owner, pkg, title="Audit UA Reject")
        assert client_a.post(
            reverse("documents:archive_retrieval_request_reject", args=[ret2.pk]),
            data={"rejection_reason": "Denied"},
            HTTP_USER_AGENT=long_ua,
        ).status_code == 302

        entries = list(DocumentAuditTrail.objects.filter(tenant=tenant_a, document=document))
        assert len(entries) >= 14
        seen_actions = {e.action_type for e in entries}
        expected_actions = {
            "archived",
            "fixity_verified",
            "worm_locked",
            "downloaded",
            "format_migrated",
            "rehydration_requested",
            "workflow_approved",
            "workflow_rejected",
            "archive_access_granted",
            "share_revoked",
        }
        assert expected_actions.issubset(seen_actions)
        for entry in entries:
            assert len(entry.user_agent) <= 255
            assert entry.user_agent == "U" * 255
