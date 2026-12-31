"""Unit tests for 13.14 Document Archival & Long-Term Preservation forms."""
from datetime import timedelta
import json

import pytest
from django import forms
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.core.models import DataArchive, OrgUnit, Party, RestoreRecord
from apps.documents.forms import (
    ArchivalPackageForm,
    ArchiveGrantIssueForm,
    ArchivePolicyForm,
    ArchiveRetrievalRequestForm,
    FormatMigrationJobForm,
)
from apps.documents.models import (
    ArchivalPackage,
    ArchivePolicy,
    ArchiveRetrievalRequest,
    Document,
    DocumentFolder,
    DocumentProcessDefinition,
    DocumentVersion,
    FormatMigrationJob,
    RecordDeclaration,
    RetentionSchedule,
    StorageVolume,
)
from apps.tenants.models import EncryptionKey

pytestmark = pytest.mark.django_db


def _archival_preservation_make_second_doc(tenant, owner, title="13.14 Second Document"):
    """Create an additional Document for mismatch tests."""
    return Document.objects.create(
        tenant=tenant,
        title=title,
        document_type="contract",
        classification="internal",
        status="published",
        owner=owner,
    )


def _archival_preservation_make_version(tenant, doc, author, label="2.0.0", major=2, minor=0):
    """Create a DocumentVersion attached to doc."""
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


def _archival_preservation_make_folder(tenant, owner, name="13.14 Folder"):
    """Create a DocumentFolder in tenant."""
    return DocumentFolder.objects.create(
        tenant=tenant,
        name=name,
        slug=name.lower().replace(" ", "-").replace(".", ""),
        owner=owner,
        is_active=True,
    )


def _archival_preservation_make_volume(tenant, code="VOL-1314-X", name="13.14 Volume"):
    """Create a StorageVolume in tenant."""
    return StorageVolume.objects.create(
        tenant=tenant,
        name=name,
        code=code,
        backend_type="local_filesystem",
        base_path=f"/var/storage/{code.lower()}",
        tier="cold",
        is_active=True,
    )


def _archival_preservation_make_retention_schedule(tenant, code="RET-1314-A"):
    """Create a RetentionSchedule in tenant."""
    return RetentionSchedule.objects.create(
        tenant=tenant,
        name=f"Retention {code}",
        code=code,
        retention_period_years=7,
        compliance_framework="iso_15489",
        retention_mode="modifiable",
    )


def _archival_preservation_make_record_declaration(tenant, doc, user, schedule=None):
    """Create a RecordDeclaration attached to doc."""
    if schedule is None:
        schedule = _archival_preservation_make_retention_schedule(
            tenant,
            code=f"RET-RD-{tenant.pk}-{doc.pk}",
        )
    return RecordDeclaration.objects.create(
        tenant=tenant,
        document=doc,
        retention_schedule=schedule,
        declared_by=user,
        record_status="active",
    )


def _archival_preservation_make_workflow(tenant, owner, code="DBPM-1314-A"):
    """Create a DocumentProcessDefinition in tenant."""
    return DocumentProcessDefinition.objects.create(
        tenant=tenant,
        name=f"Workflow {code}",
        code=code,
        owner=owner,
        status="draft",
    )


def _archival_preservation_make_org_unit(tenant, name="13.14 OrgUnit"):
    """Create an OrgUnit in tenant."""
    return OrgUnit.objects.create(
        tenant=tenant,
        name=name,
        kind="department",
    )


def _archival_preservation_make_data_archive(tenant, name="13.14 DataArchive"):
    """Create a core.DataArchive in tenant."""
    return DataArchive.objects.create(
        tenant=tenant,
        name=name,
        location=f"s3://archive/{name.lower().replace(' ', '-')}",
    )


def _archival_preservation_make_encryption_key(tenant, name="13.14 EncKey"):
    """Create a tenants.EncryptionKey in tenant."""
    return EncryptionKey.objects.create(
        tenant=tenant,
        name=name,
        prefix="enc1314",
        key_hash="c" * 64,
        status="active",
    )


def _archival_preservation_make_party(tenant, name="13.14 Party"):
    """Create a core.Party in tenant."""
    return Party.objects.create(
        tenant=tenant,
        name=name,
        kind="organization",
    )


def _archival_preservation_make_restore_record(tenant, reason="13.14 Restore"):
    """Create a core.RestoreRecord in tenant."""
    return RestoreRecord.objects.create(
        tenant=tenant,
        reason=reason,
    )


def _archival_preservation_policy_payload(**overrides):
    """Return a valid baseline POST payload for ArchivePolicyForm."""
    data = {
        "name": "Standard Cold Archive Policy",
        "code": "ARCH-STD-01",
        "description": "Archives aged documents to cold storage.",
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
        "priority": 100,
        "notes": "",
    }
    data.update(overrides)
    return data


def _archival_preservation_package_payload(document, version=None, **overrides):
    """Return a valid baseline POST payload for ArchivalPackageForm."""
    data = {
        "title": "New Preservation AIP",
        "document": document.pk,
        "version": version.pk if version is not None else "",
        "package_type": "aip",
        "package_format": "bagit",
        "storage_location": "cold/2026/new-aip",
        "archive_size_bytes": 1024,
        "detected_mime_type": "application/pdf",
        "pronom_puid": "fmt/477",
        "preservation_format": "pdf_a_2b",
        "format_risk_level": "low",
        "checksum_algorithm": "sha256",
        "expected_checksum": "d" * 64,
        "worm_mode": "governance",
        "worm_retain_until": "",
        "expires_at": "",
        "notes": "",
    }
    data.update(overrides)
    return data


def _archival_preservation_locked_package_payload(pkg, **overrides):
    """Return a payload matching pkg's current field values for locked-edit tests."""
    data = {
        "title": pkg.title,
        "document": pkg.document_id,
        "version": pkg.version_id or "",
        "policy": pkg.policy_id or "",
        "storage_volume": pkg.storage_volume_id or "",
        "original_folder": pkg.original_folder_id or "",
        "record_declaration": pkg.record_declaration_id or "",
        "core_data_archive": pkg.core_data_archive_id or "",
        "encryption_key": pkg.encryption_key_id or "",
        "package_type": pkg.package_type,
        "package_format": pkg.package_format,
        "storage_location": pkg.storage_location,
        "archive_size_bytes": pkg.archive_size_bytes if pkg.archive_size_bytes is not None else "",
        "detected_mime_type": pkg.detected_mime_type,
        "pronom_puid": pkg.pronom_puid,
        "preservation_format": pkg.preservation_format,
        "format_risk_level": pkg.format_risk_level,
        "checksum_algorithm": pkg.checksum_algorithm,
        "expected_checksum": pkg.expected_checksum,
        "worm_mode": pkg.worm_mode,
        "worm_retain_until": pkg.worm_retain_until.isoformat() if pkg.worm_retain_until else "",
        "expires_at": pkg.expires_at.isoformat() if pkg.expires_at else "",
        "notes": pkg.notes,
    }
    data.update(overrides)
    return data


def _archival_preservation_migration_payload(document, source_version, **overrides):
    """Return a valid baseline POST payload for FormatMigrationJobForm."""
    data = {
        "document": document.pk,
        "source_version": source_version.pk,
        "target_version": "",
        "archival_package": "",
        "policy": "",
        "migration_type": "pdf_a_conversion",
        "source_format": "DOCX",
        "source_pronom_puid": "fmt/412",
        "target_format": "pdf_a_2b",
        "target_pronom_puid": "fmt/477",
        "keep_original_bitstream": True,
        "conversion_engine": "manual_upload",
        "engine_version": "1.0",
        "validation_status": "not_validated",
        "validation_profile": "PDF/A-2b (ISO 19005-2)",
        "validation_report_json": "{}",
        "notes": "",
    }
    data.update(overrides)
    return data


def _archival_preservation_retrieval_payload(document, package, **overrides):
    """Return a valid baseline POST payload for ArchiveRetrievalRequestForm."""
    data = {
        "title": "Audit Rehydration Request",
        "archival_package": package.pk,
        "document": document.pk,
        "request_type": "temporary_rehydration",
        "retrieval_tier": "standard",
        "estimated_sla_hours": "12.00",
        "target_volume": "",
        "business_justification": "Required for regulatory examination.",
        "access_duration_hours": 72,
        "recipient_party": "",
        "recipient_name": "Auditor",
        "recipient_email": "auditor@example.com",
        "allow_download": True,
        "max_downloads": 5,
        "core_restore_record": "",
        "notes": "",
    }
    data.update(overrides)
    return data


class TestArchivePolicyForm:
    def test_archival_preservation_policy_excludes_system_fields(self, tenant_a):
        form = ArchivePolicyForm(tenant=tenant_a)
        for excluded in ("id", "tenant", "number", "owner", "created_at", "updated_at"):
            assert excluded not in form.fields, f"System field exposed: {excluded}"

    def test_archival_preservation_policy_valid_create_and_uppercase_code(self, tenant_a, admin_user):
        data = _archival_preservation_policy_payload(code="  arch-lower-01  ")
        form = ArchivePolicyForm(data=data, tenant=tenant_a)
        assert form.is_valid(), form.errors
        policy = form.save(commit=False)
        policy.tenant = tenant_a
        policy.owner = admin_user
        policy.save()
        assert policy.code == "ARCH-LOWER-01"
        assert policy.tenant == tenant_a
        assert policy.owner == admin_user

    def test_archival_preservation_policy_mass_assignment_ignored(self, tenant_a, tenant_b, admin_user, admin_b):
        data = _archival_preservation_policy_payload(
            code="ARCH-MASS-01",
            tenant=tenant_b.pk,
            number="DARC-FORGED-999",
            owner=admin_b.pk,
        )
        form = ArchivePolicyForm(data=data, tenant=tenant_a)
        assert form.is_valid(), form.errors
        policy = form.save(commit=False)
        policy.owner = admin_user
        policy.save()
        assert policy.tenant_id == tenant_a.pk
        assert policy.owner_id == admin_user.pk
        assert policy.number != "DARC-FORGED-999"

    def test_archival_preservation_policy_fk_querysets_tenant_scoped(
        self, tenant_a, tenant_b, admin_user, admin_b, document_folder, storage_volume
    ):
        sched_a = _archival_preservation_make_retention_schedule(tenant_a, "RET-POL-A")
        wf_a = _archival_preservation_make_workflow(tenant_a, admin_user, "DBPM-POL-A")
        org_a = _archival_preservation_make_org_unit(tenant_a, "Legal A")

        folder_b = _archival_preservation_make_folder(tenant_b, admin_b, "Secret Folder B")
        sched_b = _archival_preservation_make_retention_schedule(tenant_b, "RET-POL-B")
        vol_b = _archival_preservation_make_volume(tenant_b, "VOL-POL-B", "Secret Vol B")
        wf_b = _archival_preservation_make_workflow(tenant_b, admin_b, "DBPM-POL-B")
        org_b = _archival_preservation_make_org_unit(tenant_b, "Legal B")

        form = ArchivePolicyForm(tenant=tenant_a)
        assert document_folder in form.fields["target_folder"].queryset
        assert folder_b not in form.fields["target_folder"].queryset
        assert sched_a in form.fields["retention_schedule"].queryset
        assert sched_b not in form.fields["retention_schedule"].queryset
        assert storage_volume in form.fields["target_volume"].queryset
        assert vol_b not in form.fields["target_volume"].queryset
        assert wf_a in form.fields["workflow_definition"].queryset
        assert wf_b not in form.fields["workflow_definition"].queryset
        assert org_a in form.fields["department"].queryset
        assert org_b not in form.fields["department"].queryset

    @pytest.mark.parametrize("field_name", [
        "target_folder",
        "retention_schedule",
        "target_volume",
        "workflow_definition",
        "department",
    ])
    def test_archival_preservation_policy_rejects_cross_tenant_fk(
        self, tenant_a, tenant_b, admin_b, field_name
    ):
        foreign_objects = {
            "target_folder": lambda: _archival_preservation_make_folder(tenant_b, admin_b, f"FB {field_name}"),
            "retention_schedule": lambda: _archival_preservation_make_retention_schedule(tenant_b, "RET-FOR-B"),
            "target_volume": lambda: _archival_preservation_make_volume(tenant_b, "VOL-FOR-B", "Vol B"),
            "workflow_definition": lambda: _archival_preservation_make_workflow(tenant_b, admin_b, "DBPM-FOR-B"),
            "department": lambda: _archival_preservation_make_org_unit(tenant_b, "Org B"),
        }
        foreign = foreign_objects[field_name]()
        data = _archival_preservation_policy_payload(code=f"ARCH-FK-{field_name[:4]}", **{field_name: foreign.pk})
        form = ArchivePolicyForm(data=data, tenant=tenant_a)
        assert not form.is_valid()
        assert field_name in form.errors

    def test_archival_preservation_policy_duplicate_code_rejected_case_insensitive_per_tenant(
        self, tenant_a, tenant_b, archival_preservation_policy, archival_preservation_tenant_b_bundle
    ):
        dup_exact = ArchivePolicyForm(
            data=_archival_preservation_policy_payload(code=archival_preservation_policy.code),
            tenant=tenant_a,
        )
        assert not dup_exact.is_valid()
        assert "code" in dup_exact.errors or "__all__" in dup_exact.errors

        dup_lower = ArchivePolicyForm(
            data=_archival_preservation_policy_payload(code=archival_preservation_policy.code.lower()),
            tenant=tenant_a,
        )
        assert not dup_lower.is_valid()
        assert "code" in dup_lower.errors or "__all__" in dup_lower.errors

        # Same code in Tenant A as an existing Tenant B policy is allowed.
        cross_tenant_same_code = ArchivePolicyForm(
            data=_archival_preservation_policy_payload(code=archival_preservation_tenant_b_bundle["policy"].code),
            tenant=tenant_a,
        )
        assert cross_tenant_same_code.is_valid(), cross_tenant_same_code.errors

        # Editing the same policy while retaining its own code is allowed.
        edit_self = ArchivePolicyForm(
            data=_archival_preservation_policy_payload(
                name=archival_preservation_policy.name,
                code=archival_preservation_policy.code,
            ),
            instance=archival_preservation_policy,
            tenant=tenant_a,
        )
        assert edit_self.is_valid(), edit_self.errors

    @pytest.mark.parametrize("trigger_type", ["age_created", "age_modified", "age_published"])
    def test_archival_preservation_policy_age_threshold_required_for_age_triggers(self, tenant_a, trigger_type):
        form = ArchivePolicyForm(
            data=_archival_preservation_policy_payload(
                code=f"ARCH-{trigger_type[:8]}",
                trigger_type=trigger_type,
                age_threshold_days="",
            ),
            tenant=tenant_a,
        )
        assert not form.is_valid()
        assert "age_threshold_days" in form.errors

    def test_archival_preservation_policy_age_threshold_optional_for_non_age_trigger(self, tenant_a):
        form = ArchivePolicyForm(
            data=_archival_preservation_policy_payload(
                code="ARCH-MANUAL-01",
                trigger_type="manual",
                age_threshold_days="",
            ),
            tenant=tenant_a,
        )
        assert form.is_valid(), form.errors

    @pytest.mark.parametrize("value,expected_valid", [
        (1, True),
        (36500, True),
        (0, False),
        (-1, False),
        (36501, False),
        ("2147483648", False),
        ("99999999999999999999999999", False),
        ("not-a-number", False),
        ("1.5", False),
    ])
    def test_archival_preservation_policy_age_threshold_bounds_and_overflow(self, tenant_a, value, expected_valid):
        form = ArchivePolicyForm(
            data=_archival_preservation_policy_payload(code="ARCH-AGE-BND", age_threshold_days=value),
            tenant=tenant_a,
        )
        assert form.is_valid() is expected_valid, form.errors
        if not expected_valid:
            assert "age_threshold_days" in form.errors

    @pytest.mark.parametrize("worm_mode,years,expected_valid", [
        ("none", 0, True),
        ("none", 100, True),
        ("governance", 0, False),
        ("compliance", 0, False),
        ("governance", 1, True),
        ("compliance", 100, True),
        ("none", -1, False),
        ("none", 101, False),
        ("governance", "9999999999999999999999", False),
        ("governance", "2147483648", False),
    ])
    def test_archival_preservation_policy_worm_retention_years_bounds_and_overflow(
        self, tenant_a, worm_mode, years, expected_valid
    ):
        form = ArchivePolicyForm(
            data=_archival_preservation_policy_payload(
                code="ARCH-WORM-BND",
                default_worm_mode=worm_mode,
                default_worm_retention_years=years,
            ),
            tenant=tenant_a,
        )
        assert form.is_valid() is expected_valid, form.errors
        if not expected_valid:
            assert "default_worm_retention_years" in form.errors

    @pytest.mark.parametrize("value,expected_valid", [
        (0, True),
        (3650, True),
        (-1, False),
        (3651, False),
        ("2147483648", False),
        ("9999999999999999999999", False),
    ])
    def test_archival_preservation_policy_cooldown_days_bounds_and_overflow(self, tenant_a, value, expected_valid):
        form = ArchivePolicyForm(
            data=_archival_preservation_policy_payload(code="ARCH-COOL-BND", cooldown_days=value),
            tenant=tenant_a,
        )
        assert form.is_valid() is expected_valid, form.errors
        if not expected_valid:
            assert "cooldown_days" in form.errors

    @pytest.mark.parametrize("value,expected_valid", [
        (1, True),
        (3650, True),
        (0, False),
        (-1, False),
        (3651, False),
        ("2147483648", False),
        ("9999999999999999999999", False),
    ])
    def test_archival_preservation_policy_fixity_interval_bounds_and_overflow(self, tenant_a, value, expected_valid):
        form = ArchivePolicyForm(
            data=_archival_preservation_policy_payload(code="ARCH-FIX-BND", fixity_check_interval_days=value),
            tenant=tenant_a,
        )
        assert form.is_valid() is expected_valid, form.errors
        if not expected_valid:
            assert "fixity_check_interval_days" in form.errors


class TestArchivalPackageForm:
    def test_archival_preservation_package_excludes_system_lock_fixity_anchor_fields(self, tenant_a):
        form = ArchivalPackageForm(tenant=tenant_a)
        excluded_fields = (
            "id",
            "tenant",
            "number",
            "oais_status",
            "last_computed_checksum",
            "fixity_status",
            "last_fixity_check_at",
            "fixity_check_count",
            "vault_lock_state",
            "vault_locked_at",
            "vault_locked_by",
            "is_worm_locked",
            "anchor_method",
            "anchor_reference",
            "anchor_status",
            "anchored_at",
            "anchor_proof_json",
            "anchor_merkle_root",
            "premis_events_json",
            "premis_agents_json",
            "premis_rights_json",
            "bag_manifest_json",
            "audit_chain_hash_ref",
            "archived_by",
            "archived_at",
            "created_at",
            "updated_at",
        )
        for field in excluded_fields:
            assert field not in form.fields, f"System/lock/anchor field exposed: {field}"

    def test_archival_preservation_package_fk_querysets_tenant_scoped(
        self,
        tenant_a,
        tenant_b,
        admin_user,
        admin_b,
        document,
        document_version,
        archival_preservation_policy,
        storage_volume,
        document_folder,
        archival_preservation_tenant_b_bundle,
    ):
        rec_a = _archival_preservation_make_record_declaration(tenant_a, document, admin_user)
        arch_a = _archival_preservation_make_data_archive(tenant_a, "Archive A")
        enc_a = _archival_preservation_make_encryption_key(tenant_a, "EncKey A")

        doc_b = archival_preservation_tenant_b_bundle["document"]
        ver_b = archival_preservation_tenant_b_bundle["version"]
        pol_b = archival_preservation_tenant_b_bundle["policy"]
        vol_b = _archival_preservation_make_volume(tenant_b, "VOL-PKG-B", "Vol B")
        folder_b = _archival_preservation_make_folder(tenant_b, admin_b, "Folder B")
        rec_b = _archival_preservation_make_record_declaration(tenant_b, doc_b, admin_b)
        arch_b = _archival_preservation_make_data_archive(tenant_b, "Archive B")
        enc_b = _archival_preservation_make_encryption_key(tenant_b, "EncKey B")

        form = ArchivalPackageForm(tenant=tenant_a)
        assert document in form.fields["document"].queryset
        assert doc_b not in form.fields["document"].queryset
        assert document_version in form.fields["version"].queryset
        assert ver_b not in form.fields["version"].queryset
        assert archival_preservation_policy in form.fields["policy"].queryset
        assert pol_b not in form.fields["policy"].queryset
        assert storage_volume in form.fields["storage_volume"].queryset
        assert vol_b not in form.fields["storage_volume"].queryset
        assert document_folder in form.fields["original_folder"].queryset
        assert folder_b not in form.fields["original_folder"].queryset
        assert rec_a in form.fields["record_declaration"].queryset
        assert rec_b not in form.fields["record_declaration"].queryset
        assert arch_a in form.fields["core_data_archive"].queryset
        assert arch_b not in form.fields["core_data_archive"].queryset
        assert enc_a in form.fields["encryption_key"].queryset
        assert enc_b not in form.fields["encryption_key"].queryset

    @pytest.mark.parametrize("field_name", [
        "document",
        "version",
        "policy",
        "storage_volume",
        "original_folder",
        "record_declaration",
        "core_data_archive",
        "encryption_key",
    ])
    def test_archival_preservation_package_rejects_cross_tenant_fk(
        self,
        tenant_a,
        tenant_b,
        admin_b,
        document,
        document_version,
        archival_preservation_tenant_b_bundle,
        field_name,
    ):
        doc_b = archival_preservation_tenant_b_bundle["document"]
        foreign_factories = {
            "document": lambda: doc_b,
            "version": lambda: archival_preservation_tenant_b_bundle["version"],
            "policy": lambda: archival_preservation_tenant_b_bundle["policy"],
            "storage_volume": lambda: _archival_preservation_make_volume(tenant_b, "VOL-PFK-B", "Vol B"),
            "original_folder": lambda: _archival_preservation_make_folder(tenant_b, admin_b, "PFolder B"),
            "record_declaration": lambda: _archival_preservation_make_record_declaration(tenant_b, doc_b, admin_b),
            "core_data_archive": lambda: _archival_preservation_make_data_archive(tenant_b, "PArchive B"),
            "encryption_key": lambda: _archival_preservation_make_encryption_key(tenant_b, "PEncKey B"),
        }
        foreign = foreign_factories[field_name]()
        payload = _archival_preservation_package_payload(document, document_version)
        payload[field_name] = foreign.pk
        form = ArchivalPackageForm(data=payload, tenant=tenant_a)
        assert not form.is_valid()
        assert field_name in form.errors

    def test_archival_preservation_package_valid_create_with_matching_relations(
        self, tenant_a, admin_user, document, document_version
    ):
        rec = _archival_preservation_make_record_declaration(tenant_a, document, admin_user)
        payload = _archival_preservation_package_payload(
            document,
            document_version,
            record_declaration=rec.pk,
        )
        form = ArchivalPackageForm(data=payload, tenant=tenant_a)
        assert form.is_valid(), form.errors
        pkg = form.save(commit=False)
        pkg.archived_by = admin_user
        pkg.save()
        assert pkg.tenant_id == tenant_a.pk
        assert pkg.record_declaration_id == rec.pk

    def test_archival_preservation_package_rejects_version_document_mismatch(
        self, tenant_a, admin_user, document
    ):
        other_doc = _archival_preservation_make_second_doc(tenant_a, admin_user, "Other Doc For Ver")
        other_ver = _archival_preservation_make_version(tenant_a, other_doc, admin_user, label="1.0.0", major=1)
        payload = _archival_preservation_package_payload(document, other_ver)
        form = ArchivalPackageForm(data=payload, tenant=tenant_a)
        assert not form.is_valid()
        assert "version" in form.errors

    def test_archival_preservation_package_rejects_record_declaration_document_mismatch(
        self, tenant_a, admin_user, document, document_version
    ):
        other_doc = _archival_preservation_make_second_doc(tenant_a, admin_user, "Other Doc For Rec")
        other_rec = _archival_preservation_make_record_declaration(tenant_a, other_doc, admin_user)
        payload = _archival_preservation_package_payload(
            document,
            document_version,
            record_declaration=other_rec.pk,
        )
        form = ArchivalPackageForm(data=payload, tenant=tenant_a)
        assert not form.is_valid()
        assert "record_declaration" in form.errors

    @pytest.mark.parametrize("size,expected_valid", [
        ("", True),
        (0, True),
        (1024, True),
        (-1, False),
        (-99999, False),
        ("abc", False),
    ])
    def test_archival_preservation_package_archive_size_bytes_validation(
        self, tenant_a, document, document_version, size, expected_valid
    ):
        payload = _archival_preservation_package_payload(document, document_version, archive_size_bytes=size)
        form = ArchivalPackageForm(data=payload, tenant=tenant_a)
        assert form.is_valid() is expected_valid, form.errors
        if not expected_valid:
            assert "archive_size_bytes" in form.errors

    def test_archival_preservation_package_rejects_md5_on_new_compliance_package(
        self, tenant_a, document, document_version
    ):
        payload = _archival_preservation_package_payload(
            document,
            document_version,
            worm_mode="compliance",
            checksum_algorithm="md5_legacy",
            worm_retain_until=(timezone.now().date() + timedelta(days=365)).isoformat(),
        )
        form = ArchivalPackageForm(data=payload, tenant=tenant_a)
        assert not form.is_valid()
        assert "checksum_algorithm" in form.errors

    @pytest.mark.parametrize("worm_mode", ["none", "governance"])
    def test_archival_preservation_package_allows_md5_on_non_compliance_package(
        self, tenant_a, document, document_version, worm_mode
    ):
        payload = _archival_preservation_package_payload(
            document,
            document_version,
            worm_mode=worm_mode,
            checksum_algorithm="md5_legacy",
            expected_checksum="e" * 32,
        )
        form = ArchivalPackageForm(data=payload, tenant=tenant_a)
        assert form.is_valid(), form.errors

    @pytest.mark.parametrize("override,expected_error_field", [
        ({"worm_mode": "governance"}, "worm_mode"),
        ({"worm_mode": "none"}, "worm_mode"),
        ({"expected_checksum": "0" * 64}, "expected_checksum"),
        ({"expected_checksum": ""}, "expected_checksum"),
        ({"checksum_algorithm": "sha512"}, "checksum_algorithm"),
        ({"checksum_algorithm": "md5_legacy"}, "checksum_algorithm"),
        ({"storage_location": "tampered/path"}, "storage_location"),
        ({"package_type": "dip"}, "package_type"),
        ({"package_format": "native_flat"}, "package_format"),
        ({"archive_size_bytes": 999999}, "archive_size_bytes"),
    ])
    def test_archival_preservation_package_compliance_locked_edit_rejects_immutable_changes(
        self, tenant_a, archival_preservation_locked_package, override, expected_error_field
    ):
        payload = _archival_preservation_locked_package_payload(archival_preservation_locked_package, **override)
        form = ArchivalPackageForm(
            data=payload,
            instance=archival_preservation_locked_package,
            tenant=tenant_a,
        )
        assert not form.is_valid()
        assert expected_error_field in form.errors

    def test_archival_preservation_package_compliance_locked_edit_rejects_shortening_or_clearing_retain_until(
        self, tenant_a, archival_preservation_locked_package
    ):
        shorter_date = (archival_preservation_locked_package.worm_retain_until - timedelta(days=1)).isoformat()
        form_short = ArchivalPackageForm(
            data=_archival_preservation_locked_package_payload(
                archival_preservation_locked_package,
                worm_retain_until=shorter_date,
            ),
            instance=archival_preservation_locked_package,
            tenant=tenant_a,
        )
        assert not form_short.is_valid()
        assert "worm_retain_until" in form_short.errors

        form_clear = ArchivalPackageForm(
            data=_archival_preservation_locked_package_payload(
                archival_preservation_locked_package,
                worm_retain_until="",
            ),
            instance=archival_preservation_locked_package,
            tenant=tenant_a,
        )
        assert not form_clear.is_valid()
        assert "worm_retain_until" in form_clear.errors

    def test_archival_preservation_package_compliance_locked_edit_permits_notes_and_extending_retain_until(
        self, tenant_a, archival_preservation_locked_package
    ):
        extended_date = archival_preservation_locked_package.worm_retain_until + timedelta(days=365)
        payload = _archival_preservation_locked_package_payload(
            archival_preservation_locked_package,
            notes="Updated preservation metadata note.",
            worm_retain_until=extended_date.isoformat(),
        )
        form = ArchivalPackageForm(
            data=payload,
            instance=archival_preservation_locked_package,
            tenant=tenant_a,
        )
        assert form.is_valid(), form.errors
        updated = form.save()
        assert updated.notes == "Updated preservation metadata note."
        assert updated.worm_retain_until == extended_date


class TestFormatMigrationJobForm:
    def test_archival_preservation_migration_excludes_system_fields(self, tenant_a):
        form = FormatMigrationJobForm(tenant=tenant_a)
        excluded_fields = (
            "id",
            "tenant",
            "number",
            "job_status",
            "source_checksum_snapshot",
            "target_checksum_snapshot",
            "premis_event_recorded",
            "requested_by",
            "started_at",
            "completed_at",
            "error_message",
            "created_at",
            "updated_at",
        )
        for field in excluded_fields:
            assert field not in form.fields, f"System field exposed: {field}"

    def test_archival_preservation_migration_fk_querysets_tenant_scoped(
        self,
        tenant_a,
        document,
        document_version,
        archival_preservation_package,
        archival_preservation_policy,
        archival_preservation_tenant_b_bundle,
    ):
        form = FormatMigrationJobForm(tenant=tenant_a)
        assert document in form.fields["document"].queryset
        assert archival_preservation_tenant_b_bundle["document"] not in form.fields["document"].queryset
        assert document_version in form.fields["source_version"].queryset
        assert archival_preservation_tenant_b_bundle["version"] not in form.fields["source_version"].queryset
        assert document_version in form.fields["target_version"].queryset
        assert archival_preservation_tenant_b_bundle["version"] not in form.fields["target_version"].queryset
        assert archival_preservation_package in form.fields["archival_package"].queryset
        assert archival_preservation_tenant_b_bundle["package"] not in form.fields["archival_package"].queryset
        assert archival_preservation_policy in form.fields["policy"].queryset
        assert archival_preservation_tenant_b_bundle["policy"] not in form.fields["policy"].queryset

    @pytest.mark.parametrize("field_name,bundle_key", [
        ("document", "document"),
        ("source_version", "version"),
        ("target_version", "version"),
        ("archival_package", "package"),
        ("policy", "policy"),
    ])
    def test_archival_preservation_migration_rejects_cross_tenant_fk(
        self,
        tenant_a,
        document,
        document_version,
        archival_preservation_tenant_b_bundle,
        field_name,
        bundle_key,
    ):
        foreign = archival_preservation_tenant_b_bundle[bundle_key]
        payload = _archival_preservation_migration_payload(document, document_version)
        payload[field_name] = foreign.pk
        form = FormatMigrationJobForm(data=payload, tenant=tenant_a)
        assert not form.is_valid()
        assert field_name in form.errors

    def test_archival_preservation_migration_valid_create_with_distinct_versions(
        self, tenant_a, admin_user, document, document_version, archival_preservation_package
    ):
        target_ver = _archival_preservation_make_version(tenant_a, document, admin_user, label="1.1.0-pdfa", major=1, minor=1)
        payload = _archival_preservation_migration_payload(
            document,
            document_version,
            target_version=target_ver.pk,
            archival_package=archival_preservation_package.pk,
            validation_report_json=json.dumps({"profile": "PDF/A-2b", "compliant": True, "errors": []}),
        )
        form = FormatMigrationJobForm(data=payload, tenant=tenant_a)
        assert form.is_valid(), form.errors
        job = form.save(commit=False)
        job.requested_by = admin_user
        job.save()
        assert job.source_version_id == document_version.pk
        assert job.target_version_id == target_ver.pk

    def test_archival_preservation_migration_rejects_same_source_and_target_version(
        self, tenant_a, document, document_version
    ):
        payload = _archival_preservation_migration_payload(
            document,
            document_version,
            target_version=document_version.pk,
        )
        form = FormatMigrationJobForm(data=payload, tenant=tenant_a)
        assert not form.is_valid()
        assert "target_version" in form.errors

    def test_archival_preservation_migration_rejects_document_mismatches(
        self, tenant_a, admin_user, document, document_version
    ):
        other_doc = _archival_preservation_make_second_doc(tenant_a, admin_user, "Other Migration Doc")
        other_ver = _archival_preservation_make_version(tenant_a, other_doc, admin_user, label="1.0.0", major=1)
        other_pkg = ArchivalPackage.objects.create(
            tenant=tenant_a,
            title="Other Doc AIP",
            document=other_doc,
            version=other_ver,
            package_type="aip",
            oais_status="preserved_aip",
            checksum_algorithm="sha256",
            expected_checksum="9" * 64,
            archived_by=admin_user,
        )

        bad_src = FormatMigrationJobForm(
            data=_archival_preservation_migration_payload(document, other_ver),
            tenant=tenant_a,
        )
        assert not bad_src.is_valid()
        assert "source_version" in bad_src.errors

        bad_tgt = FormatMigrationJobForm(
            data=_archival_preservation_migration_payload(document, document_version, target_version=other_ver.pk),
            tenant=tenant_a,
        )
        assert not bad_tgt.is_valid()
        assert "target_version" in bad_tgt.errors

        bad_pkg = FormatMigrationJobForm(
            data=_archival_preservation_migration_payload(
                document,
                document_version,
                archival_package=other_pkg.pk,
            ),
            tenant=tenant_a,
        )
        assert not bad_pkg.is_valid()
        assert "archival_package" in bad_pkg.errors

    def test_archival_preservation_migration_validation_report_size_limit(
        self, tenant_a, document, document_version
    ):
        oversized = json.dumps({"blob": "x" * 70000})
        form_big = FormatMigrationJobForm(
            data=_archival_preservation_migration_payload(
                document,
                document_version,
                validation_report_json=oversized,
            ),
            tenant=tenant_a,
        )
        assert not form_big.is_valid()
        assert "validation_report_json" in form_big.errors

        # Exact boundary: 65536 bytes (as serialized by json.dumps default separators) is accepted.
        prefix = '{"b": "'
        suffix = '"}'
        exact_payload = prefix + ("a" * (65536 - len(prefix) - len(suffix))) + suffix
        assert len(json.dumps(json.loads(exact_payload)).encode("utf-8")) == 65536
        form_exact = FormatMigrationJobForm(
            data=_archival_preservation_migration_payload(
                document,
                document_version,
                validation_report_json=exact_payload,
            ),
            tenant=tenant_a,
        )
        assert form_exact.is_valid(), form_exact.errors

        # 65537 bytes is rejected.
        over_one = prefix + ("a" * (65537 - len(prefix) - len(suffix))) + suffix
        assert len(json.dumps(json.loads(over_one)).encode("utf-8")) == 65537
        form_over_one = FormatMigrationJobForm(
            data=_archival_preservation_migration_payload(
                document,
                document_version,
                validation_report_json=over_one,
            ),
            tenant=tenant_a,
        )
        assert not form_over_one.is_valid()
        assert "validation_report_json" in form_over_one.errors

    def test_archival_preservation_migration_validation_report_depth_limit(
        self, tenant_a, document, document_version
    ):
        # Depth 10 dict: valid.
        nested_10 = 1
        for _ in range(10):
            nested_10 = {"a": nested_10}
        form_10 = FormatMigrationJobForm(
            data=_archival_preservation_migration_payload(
                document,
                document_version,
                validation_report_json=json.dumps(nested_10),
            ),
            tenant=tenant_a,
        )
        assert form_10.is_valid(), form_10.errors

        # Depth 11 dict: rejected.
        nested_11 = {"a": nested_10}
        form_11 = FormatMigrationJobForm(
            data=_archival_preservation_migration_payload(
                document,
                document_version,
                validation_report_json=json.dumps(nested_11),
            ),
            tenant=tenant_a,
        )
        assert not form_11.is_valid()
        assert "validation_report_json" in form_11.errors

        # Depth 11 list: rejected.
        nested_list = 1
        for _ in range(11):
            nested_list = [nested_list]
        form_list_11 = FormatMigrationJobForm(
            data=_archival_preservation_migration_payload(
                document,
                document_version,
                validation_report_json=json.dumps(nested_list),
            ),
            tenant=tenant_a,
        )
        assert not form_list_11.is_valid()
        assert "validation_report_json" in form_list_11.errors

    def test_archival_preservation_migration_validation_report_malformed_json(
        self, tenant_a, document, document_version
    ):
        form = FormatMigrationJobForm(
            data=_archival_preservation_migration_payload(
                document,
                document_version,
                validation_report_json="{not valid json",
            ),
            tenant=tenant_a,
        )
        assert not form.is_valid()
        assert "validation_report_json" in form.errors

    def test_archival_preservation_migration_unbound_uses_single_shared_version_query(
        self, tenant_a, admin_user, document, document_version, archival_preservation_tenant_b_bundle
    ):
        _archival_preservation_make_version(tenant_a, document, admin_user, label="1.2.0", major=1, minor=2)
        ver_table = DocumentVersion._meta.db_table
        with CaptureQueriesContext(connection) as ctx:
            form = FormatMigrationJobForm(tenant=tenant_a)
            src_html = str(form["source_version"])
            tgt_html = str(form["target_version"])
        ver_queries = [q["sql"] for q in ctx.captured_queries if ver_table in q["sql"]]
        assert len(ver_queries) == 1, f"Expected 1 shared DocumentVersion query, got {len(ver_queries)}: {ver_queries}"
        assert form.fields["source_version"].widget.choices == form.fields["target_version"].widget.choices
        assert str(document_version.pk) in src_html
        assert str(document_version.pk) in tgt_html
        assert str(archival_preservation_tenant_b_bundle["version"]) not in src_html
        assert str(archival_preservation_tenant_b_bundle["version"]) not in tgt_html


class TestArchiveRetrievalRequestForm:
    def test_archival_preservation_retrieval_excludes_system_secret_workflow_fields(self, tenant_a):
        form = ArchiveRetrievalRequestForm(tenant=tenant_a)
        excluded_fields = (
            "id",
            "tenant",
            "number",
            "status",
            "requested_by",
            "requested_at",
            "approved_by",
            "approved_at",
            "rehydrated_at",
            "ready_at",
            "re_archive_due_at",
            "cooldown_until",
            "rejection_reason",
            "legal_hold_checked",
            "access_token",
            "passcode_hash",
            "grant_expires_at",
            "download_count",
            "last_accessed_at",
            "is_grant_active",
            "revoked_by",
            "revoked_at",
            "created_at",
            "updated_at",
        )
        for field in excluded_fields:
            assert field not in form.fields, f"System/secret/workflow field exposed: {field}"

    def test_archival_preservation_retrieval_fk_querysets_tenant_scoped(
        self,
        tenant_a,
        tenant_b,
        document,
        archival_preservation_package,
        storage_volume,
        archival_preservation_tenant_b_bundle,
    ):
        party_a = _archival_preservation_make_party(tenant_a, "Party A")
        restore_a = _archival_preservation_make_restore_record(tenant_a, "Restore A")

        vol_b = _archival_preservation_make_volume(tenant_b, "VOL-RET-B", "Vol B")
        party_b = _archival_preservation_make_party(tenant_b, "Party B")
        restore_b = _archival_preservation_make_restore_record(tenant_b, "Restore B")

        form = ArchiveRetrievalRequestForm(tenant=tenant_a)
        assert archival_preservation_package in form.fields["archival_package"].queryset
        assert archival_preservation_tenant_b_bundle["package"] not in form.fields["archival_package"].queryset
        assert document in form.fields["document"].queryset
        assert archival_preservation_tenant_b_bundle["document"] not in form.fields["document"].queryset
        assert storage_volume in form.fields["target_volume"].queryset
        assert vol_b not in form.fields["target_volume"].queryset
        assert party_a in form.fields["recipient_party"].queryset
        assert party_b not in form.fields["recipient_party"].queryset
        assert restore_a in form.fields["core_restore_record"].queryset
        assert restore_b not in form.fields["core_restore_record"].queryset

    @pytest.mark.parametrize("field_name", [
        "archival_package",
        "document",
        "target_volume",
        "recipient_party",
        "core_restore_record",
    ])
    def test_archival_preservation_retrieval_rejects_cross_tenant_fk(
        self,
        tenant_a,
        tenant_b,
        document,
        archival_preservation_package,
        archival_preservation_tenant_b_bundle,
        field_name,
    ):
        foreign_factories = {
            "archival_package": lambda: archival_preservation_tenant_b_bundle["package"],
            "document": lambda: archival_preservation_tenant_b_bundle["document"],
            "target_volume": lambda: _archival_preservation_make_volume(tenant_b, "VOL-RFK-B", "Vol B"),
            "recipient_party": lambda: _archival_preservation_make_party(tenant_b, "Party B FK"),
            "core_restore_record": lambda: _archival_preservation_make_restore_record(tenant_b, "Restore B FK"),
        }
        foreign = foreign_factories[field_name]()
        payload = _archival_preservation_retrieval_payload(document, archival_preservation_package)
        payload[field_name] = foreign.pk
        form = ArchiveRetrievalRequestForm(data=payload, tenant=tenant_a)
        assert not form.is_valid()
        assert field_name in form.errors

    def test_archival_preservation_retrieval_rejects_document_package_mismatch(
        self, tenant_a, admin_user, archival_preservation_package
    ):
        other_doc = _archival_preservation_make_second_doc(tenant_a, admin_user, "Mismatched Retrieval Doc")
        payload = _archival_preservation_retrieval_payload(other_doc, archival_preservation_package)
        form = ArchiveRetrievalRequestForm(data=payload, tenant=tenant_a)
        assert not form.is_valid()
        assert "document" in form.errors

    @pytest.mark.parametrize("value,expected_valid", [
        ("", True),
        ("0", True),
        ("0.00", True),
        ("12.50", True),
        ("9999.99", True),
        ("NaN", False),
        ("Infinity", False),
        ("-Infinity", False),
        ("-1", False),
        ("-0.01", False),
        ("10000", False),
        ("10000.00", False),
        ("not-decimal", False),
    ])
    def test_archival_preservation_retrieval_estimated_sla_hours_hardening(
        self, tenant_a, document, archival_preservation_package, value, expected_valid
    ):
        payload = _archival_preservation_retrieval_payload(
            document,
            archival_preservation_package,
            estimated_sla_hours=value,
        )
        form = ArchiveRetrievalRequestForm(data=payload, tenant=tenant_a)
        assert form.is_valid() is expected_valid, form.errors
        if not expected_valid:
            assert "estimated_sla_hours" in form.errors

    @pytest.mark.parametrize("value,expected_valid", [
        (1, True),
        (720, True),
        (0, False),
        (-1, False),
        (721, False),
        ("2147483648", False),
        ("999999999999999999999999", False),
    ])
    def test_archival_preservation_retrieval_access_duration_bounds_and_overflow(
        self, tenant_a, document, archival_preservation_package, value, expected_valid
    ):
        payload = _archival_preservation_retrieval_payload(
            document,
            archival_preservation_package,
            access_duration_hours=value,
        )
        form = ArchiveRetrievalRequestForm(data=payload, tenant=tenant_a)
        assert form.is_valid() is expected_valid, form.errors
        if not expected_valid:
            assert "access_duration_hours" in form.errors

    @pytest.mark.parametrize("value,expected_valid", [
        (1, True),
        (100, True),
        (0, False),
        (-1, False),
        (101, False),
        ("2147483648", False),
        ("999999999999999999999999", False),
    ])
    def test_archival_preservation_retrieval_max_downloads_bounds_and_overflow(
        self, tenant_a, document, archival_preservation_package, value, expected_valid
    ):
        payload = _archival_preservation_retrieval_payload(
            document,
            archival_preservation_package,
            max_downloads=value,
        )
        form = ArchiveRetrievalRequestForm(data=payload, tenant=tenant_a)
        assert form.is_valid() is expected_valid, form.errors
        if not expected_valid:
            assert "max_downloads" in form.errors


class TestArchiveGrantIssueForm:
    def test_archival_preservation_grant_issue_fields_and_widgets(self):
        form = ArchiveGrantIssueForm()
        assert set(form.fields.keys()) == {"grant_passcode", "duration_hours", "max_downloads", "allow_download"}
        passcode_widget = form.fields["grant_passcode"].widget
        assert isinstance(passcode_widget, forms.PasswordInput)
        assert passcode_widget.attrs.get("autocomplete") == "new-password"
        allow_dl_widget = form.fields["allow_download"].widget
        assert isinstance(allow_dl_widget, forms.CheckboxInput)
        assert "form-check" in allow_dl_widget.attrs.get("class", "").split()

    @pytest.mark.parametrize("passcode,expected_valid", [
        ("", True),
        ("123456", False),
        ("12345678", False),
        ("12345678901", False),
        ("123456789012", True),
        ("A" * 64, True),
        ("A" * 65, False),
    ])
    def test_archival_preservation_grant_issue_passcode_length(self, passcode, expected_valid):
        form = ArchiveGrantIssueForm(data={"grant_passcode": passcode})
        assert form.is_valid() is expected_valid, form.errors
        if not expected_valid:
            assert "grant_passcode" in form.errors

    def test_archival_preservation_grant_issue_blank_and_omitted_allow_download(self):
        form = ArchiveGrantIssueForm(data={})
        assert form.is_valid(), form.errors
        assert form.cleaned_data["grant_passcode"] == ""
        assert form.cleaned_data["duration_hours"] is None
        assert form.cleaned_data["max_downloads"] is None
        assert form.cleaned_data["allow_download"] is False

        form_checked = ArchiveGrantIssueForm(data={"allow_download": "on"})
        assert form_checked.is_valid(), form_checked.errors
        assert form_checked.cleaned_data["allow_download"] is True

    @pytest.mark.parametrize("value,expected_valid", [
        ("", True),
        (1, True),
        (720, True),
        (0, False),
        (-1, False),
        (721, False),
        ("2147483648", False),
        ("9999999999999999999999", False),
    ])
    def test_archival_preservation_grant_issue_duration_hours_bounds(self, value, expected_valid):
        form = ArchiveGrantIssueForm(data={"duration_hours": value})
        assert form.is_valid() is expected_valid, form.errors
        if not expected_valid:
            assert "duration_hours" in form.errors

    @pytest.mark.parametrize("value,expected_valid", [
        ("", True),
        (1, True),
        (100, True),
        (0, False),
        (-1, False),
        (101, False),
        ("2147483648", False),
        ("9999999999999999999999", False),
    ])
    def test_archival_preservation_grant_issue_max_downloads_bounds(self, value, expected_valid):
        form = ArchiveGrantIssueForm(data={"max_downloads": value})
        assert form.is_valid() is expected_valid, form.errors
        if not expected_valid:
            assert "max_downloads" in form.errors
