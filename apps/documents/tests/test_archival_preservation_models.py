"""Unit tests for 13.14 Document Archival & Long-Term Preservation models."""
from datetime import timedelta
from decimal import Decimal
import hashlib
from unittest.mock import patch

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone

from apps.core.models import OrgUnit
from apps.documents.models import (
    ArchivalPackage,
    ArchivePolicy,
    ArchiveRetrievalRequest,
    Document,
    DocumentApprovalWorkflow,
    DocumentAuditTrail,
    DocumentFolder,
    DocumentLegalHold,
    DocumentProcessDefinition,
    DocumentVersion,
    FormatMigrationJob,
    RecordDeclaration,
    RetentionSchedule,
    StorageVolume,
)

pytestmark = pytest.mark.django_db


def _archival_preservation_make_doc(tenant, owner, **kwargs):
    """Create a Document with sensible defaults for 13.14 model tests."""
    defaults = {
        "tenant": tenant,
        "title": "13.14 Helper Document",
        "document_type": "sop",
        "classification": "internal",
        "status": "published",
        "owner": owner,
    }
    defaults.update(kwargs)
    return Document.objects.create(**defaults)


def _archival_preservation_make_version(tenant, doc, author, label="2.0.0", **kwargs):
    """Create a DocumentVersion bound to doc."""
    defaults = {
        "tenant": tenant,
        "document": doc,
        "version_label": label,
        "major_number": 2,
        "minor_number": 0,
        "patch_number": 0,
        "version_type": "major",
        "status": "approved",
        "author": author,
    }
    defaults.update(kwargs)
    return DocumentVersion.objects.create(**defaults)


def _archival_preservation_make_retention_schedule(tenant, code="RET-1314-01", **kwargs):
    """Create a RetentionSchedule matching actual model fields."""
    defaults = {
        "tenant": tenant,
        "name": "13.14 Retention Schedule",
        "code": code,
        "retention_period_years": 7,
        "compliance_framework": "iso_15489",
        "retention_mode": "modifiable",
    }
    defaults.update(kwargs)
    return RetentionSchedule.objects.create(**defaults)


def _archival_preservation_make_record_declaration(tenant, doc, user, schedule=None, **kwargs):
    """Create a RecordDeclaration matching actual model fields."""
    if schedule is None:
        schedule = _archival_preservation_make_retention_schedule(
            tenant,
            code=f"RET-1314-{doc.pk}",
        )
    defaults = {
        "tenant": tenant,
        "document": doc,
        "retention_schedule": schedule,
        "declared_by": user,
        "record_status": "active",
    }
    defaults.update(kwargs)
    return RecordDeclaration.objects.create(**defaults)


def _archival_preservation_make_legal_hold(tenant, doc, user, is_active=True, **kwargs):
    """Create a DocumentLegalHold matching actual model fields."""
    defaults = {
        "tenant": tenant,
        "matter_name": "13.14 Test Matter",
        "matter_number": "MAT-1314-01",
        "hold_reason": "litigation",
        "document": doc,
        "placed_by": user,
        "is_active": is_active,
    }
    defaults.update(kwargs)
    return DocumentLegalHold.objects.create(**defaults)


def _archival_preservation_make_package(tenant, doc, user, **kwargs):
    """Create an ArchivalPackage via save()."""
    defaults = {
        "tenant": tenant,
        "title": "13.14 Helper Package",
        "document": doc,
        "package_type": "aip",
        "package_format": "bagit",
        "oais_status": "preserved_aip",
        "checksum_algorithm": "sha256",
        "expected_checksum": "c" * 64,
        "worm_mode": "governance",
        "vault_lock_state": "unlocked",
        "archived_by": user,
    }
    defaults.update(kwargs)
    return ArchivalPackage.objects.create(**defaults)


def _archival_preservation_make_process_def(tenant, owner, code="DBPM-1314-B", **kwargs):
    """Create a minimal DocumentProcessDefinition for cross-tenant FK tests."""
    defaults = {
        "tenant": tenant,
        "name": "13.14 Process Def",
        "code": code,
        "owner": owner,
    }
    defaults.update(kwargs)
    return DocumentProcessDefinition.objects.create(**defaults)


# ---------------------------------------------------------------------------
# Auto-number prefixes & uniqueness per tenant
# ---------------------------------------------------------------------------


def test_archival_preservation_auto_number_prefixes_and_str(
    archival_preservation_policy,
    archival_preservation_package,
    archival_preservation_migration_job,
    archival_preservation_retrieval_request,
):
    assert archival_preservation_policy.number.startswith("DARC-")
    assert archival_preservation_package.number.startswith("DAIP-")
    assert archival_preservation_migration_job.number.startswith("DMIG-")
    assert archival_preservation_retrieval_request.number.startswith("DRHY-")

    assert archival_preservation_policy.number in str(archival_preservation_policy)
    assert archival_preservation_policy.code in str(archival_preservation_policy)
    assert archival_preservation_package.number in str(archival_preservation_package)
    assert archival_preservation_migration_job.number in str(archival_preservation_migration_job)
    assert archival_preservation_retrieval_request.number in str(archival_preservation_retrieval_request)


def test_archival_preservation_auto_number_unique_per_tenant(
    tenant_a,
    admin_user,
    document,
    document_version,
    archival_preservation_policy,
    archival_preservation_package,
    archival_preservation_migration_job,
    archival_preservation_retrieval_request,
    archival_preservation_tenant_b_bundle,
):
    # Duplicate (tenant, number) must fail for every model
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ArchivePolicy.objects.create(
                tenant=tenant_a,
                number=archival_preservation_policy.number,
                name="Dup Policy",
                code="DUP-DARC-1",
                trigger_type="manual",
                owner=admin_user,
            )

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ArchivalPackage.objects.create(
                tenant=tenant_a,
                number=archival_preservation_package.number,
                title="Dup Package",
                document=document,
                archived_by=admin_user,
            )

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            FormatMigrationJob.objects.create(
                tenant=tenant_a,
                number=archival_preservation_migration_job.number,
                document=document,
                source_version=document_version,
                requested_by=admin_user,
            )

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ArchiveRetrievalRequest.objects.create(
                tenant=tenant_a,
                number=archival_preservation_retrieval_request.number,
                title="Dup Retrieval",
                archival_package=archival_preservation_package,
                document=document,
                business_justification="Duplicate test",
                requested_by=admin_user,
            )

    # Same number already allocated in tenant_b succeeds (uniqueness is scoped per tenant)
    b_pol = archival_preservation_tenant_b_bundle["policy"]
    b_pkg = archival_preservation_tenant_b_bundle["package"]
    b_mig = archival_preservation_tenant_b_bundle["migration"]
    b_ret = archival_preservation_tenant_b_bundle["retrieval"]

    assert b_pol.number == archival_preservation_policy.number
    assert b_pkg.number == archival_preservation_package.number
    assert b_mig.number == archival_preservation_migration_job.number
    assert b_ret.number == archival_preservation_retrieval_request.number


# ---------------------------------------------------------------------------
# ArchivePolicy tests
# ---------------------------------------------------------------------------


def test_archival_preservation_policy_code_uppercased(tenant_a, admin_user):
    pol_clean = ArchivePolicy(
        tenant=tenant_a,
        name="Lower Code Clean",
        code="  arch-lower-01  ",
        trigger_type="manual",
        owner=admin_user,
    )
    pol_clean.clean()
    assert pol_clean.code == "ARCH-LOWER-01"

    pol_save = ArchivePolicy.objects.create(
        tenant=tenant_a,
        name="Lower Code Save",
        code="  arch-lower-02  ",
        trigger_type="manual",
        owner=admin_user,
    )
    pol_save.refresh_from_db()
    assert pol_save.code == "ARCH-LOWER-02"


def test_archival_preservation_policy_unique_code_per_tenant(
    tenant_a,
    tenant_b,
    admin_user,
    admin_b,
    archival_preservation_policy,
):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ArchivePolicy.objects.create(
                tenant=tenant_a,
                name="Duplicate Code",
                code=archival_preservation_policy.code,
                trigger_type="manual",
                owner=admin_user,
            )

    other = ArchivePolicy.objects.create(
        tenant=tenant_b,
        name="Same Code Other Tenant",
        code=archival_preservation_policy.code,
        trigger_type="manual",
        owner=admin_b,
    )
    assert other.pk is not None
    assert other.code == archival_preservation_policy.code


@pytest.mark.parametrize(
    "trigger_type,age_days,should_fail",
    [
        ("age_created", None, True),
        ("age_modified", None, True),
        ("age_modified", 0, True),
        ("age_published", 36501, True),
        ("age_modified", 1, False),
        ("age_modified", 36500, False),
        ("manual", None, False),
        ("manual", 36501, True),
    ],
)
def test_archival_preservation_policy_age_threshold_validation(
    tenant_a,
    admin_user,
    trigger_type,
    age_days,
    should_fail,
):
    pol = ArchivePolicy(
        tenant=tenant_a,
        name="Bounds Policy",
        code="ARCH-BOUNDS",
        trigger_type=trigger_type,
        age_threshold_days=age_days,
        owner=admin_user,
    )
    if should_fail:
        with pytest.raises(ValidationError) as exc_info:
            pol.clean()
        assert "age_threshold_days" in exc_info.value.message_dict
    else:
        pol.clean()


def test_archival_preservation_policy_other_bounds_validation(tenant_a, admin_user):
    pol_worm_zero = ArchivePolicy(
        tenant=tenant_a,
        name="WORM Zero",
        code="WORM-0",
        trigger_type="manual",
        default_worm_mode="compliance",
        default_worm_retention_years=0,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc_info:
        pol_worm_zero.clean()
    assert "default_worm_retention_years" in exc_info.value.message_dict

    pol_worm_none_zero = ArchivePolicy(
        tenant=tenant_a,
        name="WORM None Zero",
        code="WORM-N0",
        trigger_type="manual",
        default_worm_mode="none",
        default_worm_retention_years=0,
        owner=admin_user,
    )
    pol_worm_none_zero.clean()

    pol_high = ArchivePolicy(
        tenant=tenant_a,
        name="Over Bounds",
        code="OVER-B",
        trigger_type="manual",
        default_worm_retention_years=101,
        cooldown_days=3651,
        fixity_check_interval_days=3651,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc_info:
        pol_high.clean()
    assert "default_worm_retention_years" in exc_info.value.message_dict
    assert "cooldown_days" in exc_info.value.message_dict
    assert "fixity_check_interval_days" in exc_info.value.message_dict

    pol_fix_zero = ArchivePolicy(
        tenant=tenant_a,
        name="Fixity Zero",
        code="FIX-0",
        trigger_type="manual",
        fixity_check_interval_days=0,
        owner=admin_user,
    )
    with pytest.raises(ValidationError) as exc_info:
        pol_fix_zero.clean()
    assert "fixity_check_interval_days" in exc_info.value.message_dict


def test_archival_preservation_policy_cross_tenant_fk_rejected(tenant_a, tenant_b, admin_user, admin_b):
    folder_b = DocumentFolder.objects.create(tenant=tenant_b, name="B Folder", slug="b-folder", owner=admin_b)
    sched_b = _archival_preservation_make_retention_schedule(tenant_b, code="RET-B-1314")
    vol_b = StorageVolume.objects.create(tenant=tenant_b, name="B Vol", code="VOL-B-1314", base_path="/b")
    wf_b = _archival_preservation_make_process_def(tenant_b, admin_b)
    dept_b = OrgUnit.objects.create(tenant=tenant_b, name="B Dept", kind="department")

    for field_name, foreign_obj in (
        ("target_folder", folder_b),
        ("retention_schedule", sched_b),
        ("target_volume", vol_b),
        ("workflow_definition", wf_b),
        ("department", dept_b),
    ):
        pol = ArchivePolicy(
            tenant=tenant_a,
            name="Cross Tenant Policy",
            code=f"XTNT-{field_name.upper()}"[:50],
            trigger_type="manual",
            owner=admin_user,
            **{field_name: foreign_obj},
        )
        with pytest.raises(ValidationError) as exc_info:
            pol.clean()
        assert field_name in exc_info.value.message_dict


def test_archival_preservation_policy_eligible_manual_and_missing_threshold(tenant_a, admin_user):
    _archival_preservation_make_doc(tenant_a, admin_user, title="Should Not Appear")

    manual_pol = ArchivePolicy.objects.create(
        tenant=tenant_a,
        name="Manual",
        code="ELIG-MAN",
        trigger_type="manual",
        owner=admin_user,
    )
    qs_manual = manual_pol.get_eligible_documents()
    assert list(qs_manual) == []
    assert "has_active_hold" in qs_manual.query.annotations

    qs_manual_no_preview = manual_pol.get_eligible_documents(include_preview_data=False)
    assert list(qs_manual_no_preview) == []
    assert "has_active_hold" not in qs_manual_no_preview.query.annotations

    missing_age_pol = ArchivePolicy.objects.create(
        tenant=tenant_a,
        name="Age Missing",
        code="ELIG-NOAGE",
        trigger_type="age_modified",
        age_threshold_days=None,
        owner=admin_user,
    )
    qs_missing = missing_age_pol.get_eligible_documents()
    assert list(qs_missing) == []
    assert "has_active_hold" in qs_missing.query.annotations


def test_archival_preservation_policy_eligible_age_triggers_real_dates(tenant_a, tenant_b, admin_user, admin_b):
    now = timezone.now()
    old_ts = now - timedelta(days=45)
    recent_ts = now - timedelta(days=5)

    doc_old_pub = _archival_preservation_make_doc(tenant_a, admin_user, title="Old Published", status="published")
    doc_old_draft = _archival_preservation_make_doc(tenant_a, admin_user, title="Old Draft", status="draft")
    doc_old_archived = _archival_preservation_make_doc(tenant_a, admin_user, title="Old Archived", status="archived")
    doc_recent_pub = _archival_preservation_make_doc(tenant_a, admin_user, title="Recent Published", status="published")
    doc_tenant_b = _archival_preservation_make_doc(tenant_b, admin_b, title="Tenant B Old", status="published")

    Document.objects.filter(pk__in=[doc_old_pub.pk, doc_old_draft.pk, doc_old_archived.pk, doc_tenant_b.pk]).update(
        created_at=old_ts,
        updated_at=old_ts,
    )
    Document.objects.filter(pk=doc_recent_pub.pk).update(created_at=recent_ts, updated_at=recent_ts)

    _archival_preservation_make_legal_hold(tenant_a, doc_old_pub, admin_user, is_active=True)

    pol_mod = ArchivePolicy.objects.create(
        tenant=tenant_a,
        name="Age Modified 30d",
        code="ELIG-MOD",
        trigger_type="age_modified",
        age_threshold_days=30,
        min_classification="public",
        owner=admin_user,
    )
    mod_results = list(pol_mod.get_eligible_documents())
    mod_pks = {d.pk for d in mod_results}
    assert mod_pks == {doc_old_pub.pk, doc_old_draft.pk}
    hold_map = {d.pk: d.has_active_hold for d in mod_results}
    assert hold_map[doc_old_pub.pk] is True
    assert hold_map[doc_old_draft.pk] is False

    pol_pub = ArchivePolicy.objects.create(
        tenant=tenant_a,
        name="Age Published 30d",
        code="ELIG-PUB",
        trigger_type="age_published",
        age_threshold_days=30,
        min_classification="public",
        owner=admin_user,
    )
    pub_pks = {d.pk for d in pol_pub.get_eligible_documents()}
    assert pub_pks == {doc_old_pub.pk}

    # include_preview_data=False returns docs without has_active_hold annotation
    qs_no_preview = pol_pub.get_eligible_documents(include_preview_data=False)
    assert "has_active_hold" not in qs_no_preview.query.annotations
    assert list(qs_no_preview.values_list("pk", flat=True)) == [doc_old_pub.pk]


def test_archival_preservation_policy_eligible_event_triggers(tenant_a, admin_user):
    doc_cutoff = _archival_preservation_make_doc(tenant_a, admin_user, title="Cutoff Doc")
    doc_pending_disp = _archival_preservation_make_doc(tenant_a, admin_user, title="Pending Disp Doc")
    doc_active_rec = _archival_preservation_make_doc(tenant_a, admin_user, title="Active Rec Doc")
    doc_wf_done = _archival_preservation_make_doc(tenant_a, admin_user, title="WF Approved Doc")
    doc_wf_pending = _archival_preservation_make_doc(tenant_a, admin_user, title="WF Pending Doc")
    doc_superseded = _archival_preservation_make_doc(tenant_a, admin_user, title="Superseded", status="superseded")
    doc_contract_dep = _archival_preservation_make_doc(
        tenant_a,
        admin_user,
        title="Closed Contract",
        document_type="contract",
        status="deprecated",
    )

    _archival_preservation_make_record_declaration(tenant_a, doc_cutoff, admin_user, record_status="cutoff")
    _archival_preservation_make_record_declaration(
        tenant_a, doc_pending_disp, admin_user, record_status="pending_disposition"
    )
    _archival_preservation_make_record_declaration(tenant_a, doc_active_rec, admin_user, record_status="active")

    DocumentApprovalWorkflow.objects.create(
        tenant=tenant_a,
        document=doc_wf_done,
        title="Approved WF",
        status="approved",
        initiator=admin_user,
    )
    DocumentApprovalWorkflow.objects.create(
        tenant=tenant_a,
        document=doc_wf_pending,
        title="Pending WF",
        status="pending",
        initiator=admin_user,
    )

    pol_cutoff = ArchivePolicy.objects.create(
        tenant=tenant_a, name="Cutoff", code="EV-CUT", trigger_type="event_cutoff", min_classification="public", owner=admin_user
    )
    assert set(pol_cutoff.get_eligible_documents().values_list("pk", flat=True)) == {
        doc_cutoff.pk,
        doc_pending_disp.pk,
    }

    pol_wf = ArchivePolicy.objects.create(
        tenant=tenant_a,
        name="WF Done",
        code="EV-WF",
        trigger_type="event_workflow_completed",
        min_classification="public",
        owner=admin_user,
    )
    assert set(pol_wf.get_eligible_documents().values_list("pk", flat=True)) == {doc_wf_done.pk}

    pol_sup = ArchivePolicy.objects.create(
        tenant=tenant_a,
        name="Superseded",
        code="EV-SUP",
        trigger_type="event_superseded",
        min_classification="public",
        owner=admin_user,
    )
    assert set(pol_sup.get_eligible_documents().values_list("pk", flat=True)) == {doc_superseded.pk}

    pol_contract = ArchivePolicy.objects.create(
        tenant=tenant_a,
        name="Contract Closed",
        code="EV-CTR",
        trigger_type="event_contract_closed",
        min_classification="public",
        owner=admin_user,
    )
    assert set(pol_contract.get_eligible_documents().values_list("pk", flat=True)) == {doc_contract_dep.pk}


def test_archival_preservation_policy_eligible_type_and_classification_filters(tenant_a, admin_user):
    dept = OrgUnit.objects.create(tenant=tenant_a, name="Legal", kind="department")
    d_match = _archival_preservation_make_doc(
        tenant_a,
        admin_user,
        title="Match",
        document_type="contract",
        classification="confidential",
        status="superseded",
        department=dept,
    )
    _archival_preservation_make_doc(
        tenant_a,
        admin_user,
        title="Low Class",
        document_type="contract",
        classification="internal",
        status="superseded",
        department=dept,
    )
    _archival_preservation_make_doc(
        tenant_a,
        admin_user,
        title="Wrong Type",
        document_type="sop",
        classification="restricted",
        status="superseded",
        department=dept,
    )
    pol = ArchivePolicy.objects.create(
        tenant=tenant_a,
        name="Scoped Policy",
        code="ELIG-SCOPED",
        trigger_type="event_superseded",
        target_document_type="contract",
        min_classification="confidential",
        department=dept,
        owner=admin_user,
    )
    assert list(pol.get_eligible_documents().values_list("pk", flat=True)) == [d_match.pk]


def test_archival_preservation_policy_badges(tenant_a, admin_user):
    pol = ArchivePolicy(
        tenant=tenant_a,
        name="Badges",
        code="BADGE-1",
        trigger_type="event_workflow_completed",
        default_worm_mode="compliance",
        is_active=True,
        owner=admin_user,
    )
    assert pol.status_badge == "badge-green"
    assert pol.trigger_type_badge == "badge-green"
    assert pol.worm_mode_badge == "badge-red"

    pol.is_active = False
    pol.trigger_type = "unknown_trigger"
    pol.default_worm_mode = "unknown_mode"
    assert pol.status_badge == "badge-muted"
    assert pol.trigger_type_badge == "badge-slate"
    assert pol.worm_mode_badge == "badge-slate"


# ---------------------------------------------------------------------------
# ArchivalPackage tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "size_bytes,expected",
    [
        (None, "—"),
        (0, "0 B"),
        (512, "512 B"),
        (2048, "2.0 KB"),
        (5 * 1024 * 1024, "5.0 MB"),
        (2 * 1024 * 1024 * 1024, "2.00 GB"),
    ],
)
def test_archival_preservation_package_display_size(archival_preservation_package, size_bytes, expected):
    archival_preservation_package.archive_size_bytes = size_bytes
    assert archival_preservation_package.display_size == expected


def test_archival_preservation_package_is_under_legal_hold_live(
    tenant_a,
    admin_user,
    document,
    archival_preservation_package,
):
    assert archival_preservation_package.is_under_legal_hold is False
    hold = _archival_preservation_make_legal_hold(tenant_a, document, admin_user, is_active=True)
    assert archival_preservation_package.is_under_legal_hold is True
    hold.release_hold(admin_user, "Audit closed")
    assert archival_preservation_package.is_under_legal_hold is False

    unsaved = ArchivalPackage(title="No Doc")
    assert unsaved.is_under_legal_hold is False


def test_archival_preservation_package_compute_merkle_root(
    tenant_a,
    admin_user,
    document,
    document_version,
    archival_preservation_package,
):
    pkg = archival_preservation_package
    pkg.bag_manifest_json = {"b": "2", "a": "1"}
    base_root = pkg.compute_merkle_root()
    assert len(base_root) == 64
    assert pkg.compute_merkle_root() == base_root

    # Dict key insertion order must not change deterministic root
    pkg.bag_manifest_json = {"a": "1", "b": "2"}
    assert pkg.compute_merkle_root() == base_root

    other_doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Other Merkle Doc")
    other_ver = _archival_preservation_make_version(tenant_a, document, admin_user, label="3.0.0")

    mutations = [
        ("checksum_algorithm", "sha512"),
        ("worm_mode", "compliance"),
        ("worm_retain_until", timezone.localdate() + timedelta(days=365)),
        ("document_id", other_doc.pk),
        ("version_id", other_ver.pk),
        ("expected_checksum", "d" * 64),
        ("audit_chain_hash_ref", "e" * 64),
        ("bag_manifest_json", {"a": "1", "b": "999"}),
    ]
    for attr, new_val in mutations:
        old_val = getattr(pkg, attr)
        setattr(pkg, attr, new_val)
        assert pkg.compute_merkle_root() != base_root, f"Merkle root did not change when {attr} changed"
        setattr(pkg, attr, old_val)


def test_archival_preservation_package_verify_fixity_no_file(admin_user, archival_preservation_package):
    pkg = archival_preservation_package
    assert not pkg.version.file
    result = pkg.verify_fixity(actor=admin_user)
    pkg.refresh_from_db()
    assert result == "unverified"
    assert pkg.fixity_status == "unverified"
    assert pkg.last_computed_checksum == ""
    assert pkg.fixity_check_count == 1
    assert pkg.last_fixity_check_at is not None
    assert pkg.premis_events_json[-1]["event_type"] == "fixity_check"
    assert pkg.premis_events_json[-1]["outcome"] == "unverified"


def test_archival_preservation_package_verify_fixity_real_file_match_mismatch_error(
    tmp_path,
    tenant_a,
    admin_user,
    document,
):
    payload = b"NavERP archival preservation bitstream payload 13.14"
    expected_sha256 = hashlib.sha256(payload).hexdigest()

    with override_settings(MEDIA_ROOT=str(tmp_path)):
        uploaded = SimpleUploadedFile("preserve.pdf", payload, content_type="application/pdf")
        ver = _archival_preservation_make_version(
            tenant_a,
            document,
            admin_user,
            label="fixity-1.0",
            file=uploaded,
        )
        pkg = _archival_preservation_make_package(
            tenant_a,
            document,
            admin_user,
            version=ver,
            checksum_algorithm="sha256",
            expected_checksum=expected_sha256,
        )

        # Matching digest -> valid
        assert pkg.verify_fixity(actor=admin_user) == "valid"
        pkg.refresh_from_db()
        assert pkg.fixity_status == "valid"
        assert pkg.last_computed_checksum == expected_sha256
        assert pkg.fixity_check_count == 1

        # Mismatched expected checksum -> mismatch
        ArchivalPackage.objects.filter(pk=pkg.pk).update(expected_checksum="0" * 64)
        pkg.refresh_from_db()
        assert pkg.verify_fixity(actor=admin_user) == "mismatch"
        pkg.refresh_from_db()
        assert pkg.fixity_status == "mismatch"
        assert pkg.last_computed_checksum == expected_sha256
        assert pkg.fixity_check_count == 2

        # Missing underlying file -> error (never valid)
        ver.file.storage.delete(ver.file.name)
        assert pkg.verify_fixity(actor=admin_user) == "error"
        pkg.refresh_from_db()
        assert pkg.fixity_status == "error"
        assert pkg.last_computed_checksum == ""


def test_archival_preservation_package_verify_fixity_does_not_overwrite_blank_expected_checksum(
    tmp_path,
    tenant_a,
    admin_user,
    document,
):
    payload = b"Bit-for-bit test content for I5"
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        uploaded = SimpleUploadedFile("i5.pdf", payload, content_type="application/pdf")
        ver = _archival_preservation_make_version(
            tenant_a,
            document,
            admin_user,
            label="i5-1.0",
            file=uploaded,
        )
        assert ver.file_hash != ""

        pkg = _archival_preservation_make_package(
            tenant_a,
            document,
            admin_user,
            version=ver,
            checksum_algorithm="sha256",
            expected_checksum="",
        )
        # Bypass save() auto-snapshot so expected_checksum is truly blank in DB
        ArchivalPackage.objects.filter(pk=pkg.pk).update(expected_checksum="")
        pkg.refresh_from_db()
        assert pkg.expected_checksum == ""

        result = pkg.verify_fixity(actor=admin_user)
        assert result == "unverified"
        assert pkg.expected_checksum == ""
        pkg.refresh_from_db()
        assert pkg.expected_checksum == ""
        assert pkg.fixity_status == "unverified"


def test_archival_preservation_package_advance_vault_lock_validation(tenant_a, admin_user, document):
    pkg_none = _archival_preservation_make_package(tenant_a, document, admin_user, worm_mode="none")
    with pytest.raises(ValidationError):
        pkg_none.advance_vault_lock(admin_user)

    # Compliance with worm_retain_until=None fails at step 2
    pkg_no_date = _archival_preservation_make_package(
        tenant_a,
        document,
        admin_user,
        worm_mode="compliance",
        worm_retain_until=None,
        expected_checksum="a" * 64,
    )
    assert pkg_no_date.advance_vault_lock(admin_user) == "lock_in_progress"
    with pytest.raises(ValidationError):
        pkg_no_date.advance_vault_lock(admin_user)

    # Compliance with past retention date fails at step 2
    pkg_past_date = _archival_preservation_make_package(
        tenant_a,
        document,
        admin_user,
        worm_mode="compliance",
        worm_retain_until=timezone.localdate() - timedelta(days=1),
        expected_checksum="a" * 64,
    )
    assert pkg_past_date.advance_vault_lock(admin_user) == "lock_in_progress"
    with pytest.raises(ValidationError):
        pkg_past_date.advance_vault_lock(admin_user)

    # Compliance with blank expected_checksum fails at step 2 (C3)
    pkg_blank_sum = _archival_preservation_make_package(
        tenant_a,
        document,
        admin_user,
        worm_mode="compliance",
        worm_retain_until=timezone.localdate() + timedelta(days=365),
        expected_checksum="",
    )
    assert pkg_blank_sum.advance_vault_lock(admin_user) == "lock_in_progress"
    with pytest.raises(ValidationError):
        pkg_blank_sum.advance_vault_lock(admin_user)


def test_archival_preservation_package_advance_vault_lock_two_step(tenant_a, admin_user, document):
    pkg = _archival_preservation_make_package(
        tenant_a,
        document,
        admin_user,
        worm_mode="compliance",
        worm_retain_until=timezone.localdate() + timedelta(days=365),
        expected_checksum="f" * 64,
    )
    assert pkg.vault_lock_state == "unlocked"
    assert pkg.is_worm_locked is False

    state1 = pkg.advance_vault_lock(admin_user)
    pkg.refresh_from_db()
    assert state1 == "lock_in_progress"
    assert pkg.vault_lock_state == "lock_in_progress"
    assert pkg.is_worm_locked is False
    assert pkg.is_compliance_locked is False

    state2 = pkg.advance_vault_lock(admin_user)
    pkg.refresh_from_db()
    assert state2 == "locked_immutable"
    assert pkg.vault_lock_state == "locked_immutable"
    assert pkg.is_worm_locked is True
    assert pkg.is_compliance_locked is True
    assert pkg.vault_locked_at is not None
    assert pkg.vault_locked_by == admin_user
    assert [e["event_type"] for e in pkg.premis_events_json[-2:]] == [
        "vault_lock_initiated",
        "vault_lock_completed",
    ]

    with pytest.raises(ValidationError):
        pkg.advance_vault_lock(admin_user)


@pytest.mark.parametrize(
    "field_name,expected_error_key",
    [
        ("worm_mode", "worm_mode"),
        ("vault_lock_state", "vault_lock_state"),
        ("worm_retain_until_shorten", "worm_retain_until"),
        ("worm_retain_until_clear", "worm_retain_until"),
        ("expected_checksum", "expected_checksum"),
        ("checksum_algorithm", "checksum_algorithm"),
        ("document", "document"),
        ("version", "version"),
        ("package_type", "package_type"),
        ("package_format", "package_format"),
        ("storage_volume", "storage_volume"),
        ("storage_location", "storage_location"),
        ("archive_size_bytes", "archive_size_bytes"),
        ("anchor_method", "anchor_method"),
        ("anchor_reference", "anchor_reference"),
        ("oais_status_destroyed", "oais_status"),
        ("oais_status_expired", "oais_status"),
    ],
)
def test_archival_preservation_package_compliance_immutability_clean_and_save(
    tenant_a,
    admin_user,
    document,
    archival_preservation_locked_package,
    field_name,
    expected_error_key,
):
    other_doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Tamper Doc")
    other_ver = _archival_preservation_make_version(tenant_a, document, admin_user, label="9.9.9")
    other_vol = StorageVolume.objects.create(tenant=tenant_a, name="Other Vol", code="VOL-999", base_path="/other")

    def _apply_mutation(pkg):
        if field_name == "worm_mode":
            pkg.worm_mode = "governance"
            return ["worm_mode"]
        if field_name == "vault_lock_state":
            pkg.vault_lock_state = "unlocked"
            return ["vault_lock_state"]
        if field_name == "worm_retain_until_shorten":
            pkg.worm_retain_until = pkg.worm_retain_until - timedelta(days=1)
            return ["worm_retain_until"]
        if field_name == "worm_retain_until_clear":
            pkg.worm_retain_until = None
            return ["worm_retain_until"]
        if field_name == "expected_checksum":
            pkg.expected_checksum = "0" * 64
            return ["expected_checksum"]
        if field_name == "checksum_algorithm":
            pkg.checksum_algorithm = "sha512"
            return ["checksum_algorithm"]
        if field_name == "document":
            pkg.document = other_doc
            return ["document"]
        if field_name == "version":
            pkg.version = other_ver
            return ["version"]
        if field_name == "package_type":
            pkg.package_type = "dip"
            return ["package_type"]
        if field_name == "package_format":
            pkg.package_format = "native_flat"
            return ["package_format"]
        if field_name == "storage_volume":
            pkg.storage_volume = other_vol
            return ["storage_volume"]
        if field_name == "storage_location":
            pkg.storage_location = "tampered/path"
            return ["storage_location"]
        if field_name == "archive_size_bytes":
            pkg.archive_size_bytes = 999999
            return ["archive_size_bytes"]
        if field_name == "anchor_method":
            pkg.anchor_method = "internal_chain_hash"
            return ["anchor_method"]
        if field_name == "anchor_reference":
            pkg.anchor_reference = "tampered-ref"
            return ["anchor_reference"]
        if field_name == "oais_status_destroyed":
            pkg.oais_status = "destroyed"
            return ["oais_status"]
        if field_name == "oais_status_expired":
            pkg.oais_status = "expired"
            return ["oais_status"]
        raise AssertionError(f"Unhandled field_name={field_name}")

    # 1) clean() must reject
    pkg = ArchivalPackage.objects.get(pk=archival_preservation_locked_package.pk)
    update_fields = _apply_mutation(pkg)
    with pytest.raises(ValidationError) as exc_clean:
        pkg.clean()
    assert expected_error_key in exc_clean.value.message_dict

    # 2) full save() without calling clean() must reject
    pkg2 = ArchivalPackage.objects.get(pk=archival_preservation_locked_package.pk)
    _apply_mutation(pkg2)
    with pytest.raises(ValidationError) as exc_save:
        pkg2.save()
    assert expected_error_key in exc_save.value.message_dict

    # 3) targeted save(update_fields=...) must reject
    pkg3 = ArchivalPackage.objects.get(pk=archival_preservation_locked_package.pk)
    _apply_mutation(pkg3)
    with pytest.raises(ValidationError) as exc_uf:
        pkg3.save(update_fields=update_fields)
    assert expected_error_key in exc_uf.value.message_dict


def test_archival_preservation_package_compliance_allows_notes_and_extending_retention(
    archival_preservation_locked_package,
):
    pkg = archival_preservation_locked_package
    new_date = pkg.worm_retain_until + timedelta(days=365)
    pkg.notes = "Compliance audit note"
    pkg.worm_retain_until = new_date
    pkg.full_clean()
    pkg.save()
    pkg.refresh_from_db()
    assert pkg.notes == "Compliance audit note"
    assert pkg.worm_retain_until == new_date


def test_archival_preservation_package_delete_guards(
    tenant_a,
    admin_user,
    document,
    archival_preservation_locked_package,
):
    # Compliance lock blocks delete
    with pytest.raises(ValidationError):
        archival_preservation_locked_package.delete()

    # Legal hold blocks delete on unlocked package
    unlocked = _archival_preservation_make_package(tenant_a, document, admin_user, title="Hold Delete Test")
    hold = _archival_preservation_make_legal_hold(tenant_a, document, admin_user, is_active=True)
    with pytest.raises(ValidationError):
        unlocked.delete()

    # After hold release, unlocked governance package can be deleted
    hold.release_hold(admin_user, "Resolved")
    deleted_count, _ = unlocked.delete()
    assert deleted_count == 1


def test_archival_preservation_package_oais_destroyed_blocked_under_legal_hold(
    tenant_a,
    admin_user,
    document,
    archival_preservation_package,
):
    _archival_preservation_make_legal_hold(tenant_a, document, admin_user, is_active=True)

    for target_status in ("destroyed", "expired"):
        pkg = ArchivalPackage.objects.get(pk=archival_preservation_package.pk)
        pkg.oais_status = target_status
        with pytest.raises(ValidationError) as exc_clean:
            pkg.clean()
        assert "oais_status" in exc_clean.value.message_dict

        with pytest.raises(ValidationError) as exc_save:
            pkg.save()
        assert "oais_status" in exc_save.value.message_dict

        with pytest.raises(ValidationError) as exc_uf:
            pkg.save(update_fields=["oais_status"])
        assert "oais_status" in exc_uf.value.message_dict


def test_archival_preservation_package_change_document_blocked_with_hold_or_links(
    tenant_a,
    admin_user,
    document,
    document_version,
):
    other_doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Reassign Target")

    pkg_hold = _archival_preservation_make_package(tenant_a, document, admin_user, title="Hold Reassign")
    hold = _archival_preservation_make_legal_hold(tenant_a, document, admin_user, is_active=True)
    pkg_hold.document = other_doc
    with pytest.raises(ValidationError) as exc_hold:
        pkg_hold.save()
    assert "document" in exc_hold.value.message_dict
    hold.release_hold(admin_user, "Released")

    pkg_mig = _archival_preservation_make_package(tenant_a, document, admin_user, title="Linked Mig")
    FormatMigrationJob.objects.create(
        tenant=tenant_a,
        document=document,
        source_version=document_version,
        archival_package=pkg_mig,
        requested_by=admin_user,
    )
    pkg_mig.document = other_doc
    with pytest.raises(ValidationError) as exc_mig:
        pkg_mig.save()
    assert "document" in exc_mig.value.message_dict


def test_archival_preservation_package_cross_tenant_and_mismatch_validation(
    tenant_a,
    tenant_b,
    admin_user,
    admin_b,
    document,
    archival_preservation_tenant_b_bundle,
):
    folder_b = DocumentFolder.objects.create(tenant=tenant_b, name="B Fld", slug="b-fld-pkg", owner=admin_b)
    vol_b = StorageVolume.objects.create(tenant=tenant_b, name="B Vol", code="VOL-B-PKG", base_path="/bp")
    rec_b = _archival_preservation_make_record_declaration(
        tenant_b, archival_preservation_tenant_b_bundle["document"], admin_b
    )

    for field_name, foreign_obj in (
        ("document", archival_preservation_tenant_b_bundle["document"]),
        ("version", archival_preservation_tenant_b_bundle["version"]),
        ("policy", archival_preservation_tenant_b_bundle["policy"]),
        ("storage_volume", vol_b),
        ("original_folder", folder_b),
        ("record_declaration", rec_b),
    ):
        pkg = ArchivalPackage(
            tenant=tenant_a,
            title="Cross Tenant Pkg",
            document=document if field_name != "document" else foreign_obj,
            archived_by=admin_user,
            **({} if field_name == "document" else {field_name: foreign_obj}),
        )
        with pytest.raises(ValidationError) as exc_info:
            pkg.clean()
        assert field_name in exc_info.value.message_dict

    # Same-tenant version belonging to a different document
    other_doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Other Doc Same Tenant")
    other_ver = _archival_preservation_make_version(tenant_a, other_doc, admin_user, label="1.0-other")
    pkg_ver_mismatch = ArchivalPackage(
        tenant=tenant_a,
        title="Ver Mismatch",
        document=document,
        version=other_ver,
        archived_by=admin_user,
    )
    with pytest.raises(ValidationError) as exc_ver:
        pkg_ver_mismatch.clean()
    assert "version" in exc_ver.value.message_dict

    # Same-tenant record_declaration belonging to a different document
    other_rec = _archival_preservation_make_record_declaration(tenant_a, other_doc, admin_user)
    pkg_rec_mismatch = ArchivalPackage(
        tenant=tenant_a,
        title="Rec Mismatch",
        document=document,
        record_declaration=other_rec,
        archived_by=admin_user,
    )
    with pytest.raises(ValidationError) as exc_rec:
        pkg_rec_mismatch.clean()
    assert "record_declaration" in exc_rec.value.message_dict

    # Negative archive size
    pkg_neg = ArchivalPackage(
        tenant=tenant_a,
        title="Neg Size",
        document=document,
        archive_size_bytes=-1,
        archived_by=admin_user,
    )
    with pytest.raises(ValidationError) as exc_neg:
        pkg_neg.clean()
    assert "archive_size_bytes" in exc_neg.value.message_dict


def test_archival_preservation_package_auto_snapshots_and_badges(tenant_a, admin_user, document):
    ver = _archival_preservation_make_version(
        tenant_a,
        document,
        admin_user,
        label="snap-1.0",
        file_hash="ABCDEF" + "0" * 58,
    )
    audit = DocumentAuditTrail.objects.create(
        tenant=tenant_a,
        document=document,
        version=ver,
        actor=admin_user,
        actor_email_snapshot="admin@acme.com",
        action_type="archived",
        document_number_snapshot=document.number,
        document_title_snapshot=document.title,
        is_success=True,
    )

    pkg = ArchivalPackage.objects.create(
        tenant=tenant_a,
        title="Snapshot Package",
        document=document,
        version=ver,
        oais_status="preserved_aip",
        checksum_algorithm="sha256",
        expected_checksum="",
        worm_mode="governance",
        vault_lock_state="locked_immutable",
        archived_by=admin_user,
    )
    assert pkg.expected_checksum == ver.file_hash.lower()
    assert pkg.audit_chain_hash_ref == audit.chain_hash
    assert pkg.is_worm_locked is True
    assert pkg.is_compliance_locked is False
    assert pkg.archived_at is not None

    assert pkg.oais_status_badge == "badge-green"
    assert pkg.fixity_status_badge == "badge-slate"
    assert pkg.format_risk_badge == "badge-green"
    assert pkg.worm_mode_badge == "badge-amber"
    assert pkg.vault_lock_badge == "badge-green"
    assert pkg.anchor_status_badge == "badge-muted"
    assert pkg.package_type_badge == "badge-green"


# ---------------------------------------------------------------------------
# FormatMigrationJob tests
# ---------------------------------------------------------------------------


def test_archival_preservation_migration_dual_copy_invariant(tenant_a, admin_user, document, document_version):
    same_ver_job = FormatMigrationJob(
        tenant=tenant_a,
        document=document,
        source_version=document_version,
        target_version=document_version,
        requested_by=admin_user,
    )
    with pytest.raises(ValidationError) as exc_info:
        same_ver_job.clean()
    assert "target_version" in exc_info.value.message_dict

    distinct_ver = _archival_preservation_make_version(tenant_a, document, admin_user, label="2.0-pdfa")
    valid_job = FormatMigrationJob(
        tenant=tenant_a,
        document=document,
        source_version=document_version,
        target_version=distinct_ver,
        requested_by=admin_user,
    )
    valid_job.clean()


def test_archival_preservation_migration_same_document_checks(tenant_a, admin_user, document, document_version):
    other_doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Other Mig Doc")
    other_ver = _archival_preservation_make_version(tenant_a, other_doc, admin_user, label="1.0-other")
    other_pkg = _archival_preservation_make_package(tenant_a, other_doc, admin_user, title="Other Doc Pkg")

    job_src = FormatMigrationJob(
        tenant=tenant_a,
        document=document,
        source_version=other_ver,
        requested_by=admin_user,
    )
    with pytest.raises(ValidationError) as exc_src:
        job_src.clean()
    assert "source_version" in exc_src.value.message_dict

    job_tgt = FormatMigrationJob(
        tenant=tenant_a,
        document=document,
        source_version=document_version,
        target_version=other_ver,
        requested_by=admin_user,
    )
    with pytest.raises(ValidationError) as exc_tgt:
        job_tgt.clean()
    assert "target_version" in exc_tgt.value.message_dict

    job_pkg = FormatMigrationJob(
        tenant=tenant_a,
        document=document,
        source_version=document_version,
        archival_package=other_pkg,
        requested_by=admin_user,
    )
    with pytest.raises(ValidationError) as exc_pkg:
        job_pkg.clean()
    assert "archival_package" in exc_pkg.value.message_dict


def test_archival_preservation_migration_checksum_snapshotting(tenant_a, admin_user, document):
    src_ver = _archival_preservation_make_version(
        tenant_a, document, admin_user, label="src-snap", file_hash="11AA" + "0" * 60
    )
    tgt_ver = _archival_preservation_make_version(
        tenant_a, document, admin_user, label="tgt-snap", file_hash="22BB" + "0" * 60
    )
    job = FormatMigrationJob.objects.create(
        tenant=tenant_a,
        document=document,
        source_version=src_ver,
        target_version=tgt_ver,
        requested_by=admin_user,
    )
    assert job.source_checksum_snapshot == src_ver.file_hash.lower()
    assert job.target_checksum_snapshot == tgt_ver.file_hash.lower()

    # Explicit snapshot must not be overwritten
    explicit = FormatMigrationJob.objects.create(
        tenant=tenant_a,
        document=document,
        source_version=src_ver,
        target_version=tgt_ver,
        source_checksum_snapshot="explicit-src",
        target_checksum_snapshot="explicit-tgt",
        requested_by=admin_user,
    )
    assert explicit.source_checksum_snapshot == "explicit-src"
    assert explicit.target_checksum_snapshot == "explicit-tgt"


def test_archival_preservation_migration_cross_tenant_fks(
    tenant_a,
    admin_user,
    document,
    document_version,
    archival_preservation_tenant_b_bundle,
):
    for field_name in ("document", "source_version", "target_version", "archival_package", "policy"):
        key_map = {
            "document": "document",
            "source_version": "version",
            "target_version": "version",
            "archival_package": "package",
            "policy": "policy",
        }
        kwargs = {
            "tenant": tenant_a,
            "document": document,
            "source_version": document_version,
            "requested_by": admin_user,
        }
        kwargs[field_name] = archival_preservation_tenant_b_bundle[key_map[field_name]]
        job = FormatMigrationJob(**kwargs)
        with pytest.raises(ValidationError) as exc_info:
            job.clean()
        assert field_name in exc_info.value.message_dict


def test_archival_preservation_migration_badges(archival_preservation_migration_job):
    job = archival_preservation_migration_job
    assert job.job_status_badge == "badge-slate"
    assert job.validation_status_badge == "badge-slate"
    assert job.migration_type_badge == "badge-green"

    job.job_status = "failed"
    job.validation_status = "passed"
    job.migration_type = "obsolescence_migration"
    assert job.job_status_badge == "badge-red"
    assert job.validation_status_badge == "badge-green"
    assert job.migration_type_badge == "badge-amber"


# ---------------------------------------------------------------------------
# ArchiveRetrievalRequest tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sla_hours,expected",
    [
        (None, "—"),
        (Decimal("0.00"), "0.00 h"),
        (Decimal("12.00"), "12.00 h"),
    ],
)
def test_archival_preservation_retrieval_display_sla_hours(
    archival_preservation_retrieval_request,
    sla_hours,
    expected,
):
    archival_preservation_retrieval_request.estimated_sla_hours = sla_hours
    assert archival_preservation_retrieval_request.display_sla_hours == expected


@pytest.mark.parametrize(
    "sla_hours,should_fail",
    [
        (Decimal("NaN"), True),
        (Decimal("Infinity"), True),
        (Decimal("-Infinity"), True),
        (Decimal("-0.01"), True),
        (Decimal("10000.00"), True),
        (Decimal("0.00"), False),
        (Decimal("9999.99"), False),
        (None, False),
    ],
)
def test_archival_preservation_retrieval_sla_hours_validation(
    tenant_a,
    admin_user,
    document,
    archival_preservation_package,
    sla_hours,
    should_fail,
):
    req = ArchiveRetrievalRequest(
        tenant=tenant_a,
        title="SLA Test",
        archival_package=archival_preservation_package,
        document=document,
        business_justification="Testing SLA bounds",
        estimated_sla_hours=sla_hours,
        requested_by=admin_user,
    )
    if should_fail:
        with pytest.raises(ValidationError) as exc_info:
            req.clean()
        assert "estimated_sla_hours" in exc_info.value.message_dict
    else:
        req.clean()


@pytest.mark.parametrize(
    "duration,downloads,bad_fields",
    [
        (0, 5, {"access_duration_hours"}),
        (721, 5, {"access_duration_hours"}),
        (72, 0, {"max_downloads"}),
        (72, 101, {"max_downloads"}),
        (1, 1, set()),
        (720, 100, set()),
    ],
)
def test_archival_preservation_retrieval_duration_and_downloads_bounds(
    tenant_a,
    admin_user,
    document,
    archival_preservation_package,
    duration,
    downloads,
    bad_fields,
):
    req = ArchiveRetrievalRequest(
        tenant=tenant_a,
        title="Bounds Test",
        archival_package=archival_preservation_package,
        document=document,
        business_justification="Testing bounds",
        access_duration_hours=duration,
        max_downloads=downloads,
        requested_by=admin_user,
    )
    if bad_fields:
        with pytest.raises(ValidationError) as exc_info:
            req.clean()
        assert bad_fields.issubset(exc_info.value.message_dict.keys())
    else:
        req.clean()


def test_archival_preservation_retrieval_access_token_uniqueness_and_retry_exhaustion(
    tenant_a,
    admin_user,
    document,
    archival_preservation_package,
    archival_preservation_retrieval_request,
):
    existing_token = archival_preservation_retrieval_request.access_token
    assert existing_token

    # Explicit duplicate access_token violates unique constraint
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ArchiveRetrievalRequest.objects.create(
                tenant=tenant_a,
                title="Dup Token",
                archival_package=archival_preservation_package,
                document=document,
                business_justification="Duplicate token test",
                access_token=existing_token,
                requested_by=admin_user,
            )

    # Collision retry exhaustion in _allocate_access_token raises IntegrityError (L62, M5)
    candidate = ArchiveRetrievalRequest(
        tenant=tenant_a,
        title="Collision Exhausted",
        archival_package=archival_preservation_package,
        document=document,
        business_justification="Retry test",
        requested_by=admin_user,
    )
    with patch(
        "apps.documents.models.ArchivalPreservation.ArchiveRetrievalRequests.secrets.token_urlsafe",
        return_value=existing_token,
    ):
        with pytest.raises(IntegrityError, match="5 attempts"):
            candidate.save()

    # Recovers when collision clears before the 5th attempt
    with patch(
        "apps.documents.models.ArchivalPreservation.ArchiveRetrievalRequests.secrets.token_urlsafe",
        side_effect=[existing_token, existing_token, "unique-token-recovered-1314"],
    ):
        candidate.save()
    assert candidate.access_token == "unique-token-recovered-1314"


def test_archival_preservation_retrieval_passcode_pbkdf2_hashing(archival_preservation_retrieval_request):
    from django.contrib.auth.hashers import is_password_usable

    req = archival_preservation_retrieval_request
    assert req.check_passcode("anything") is False

    # settings_test.py uses fast MD5 hasher; verify set_passcode delegates to Django's configured hasher
    req.set_passcode("MyS3cr3tPass!")
    assert req.passcode_hash != "MyS3cr3tPass!"
    assert "MyS3cr3tPass!" not in req.passcode_hash
    assert is_password_usable(req.passcode_hash) is True
    assert req.check_passcode("MyS3cr3tPass!") is True
    assert req.check_passcode("WrongPass") is False
    assert req.check_passcode("") is False
    assert req.check_passcode(None) is False

    # With PBKDF2 configured (production default), hash uses pbkdf2_sha256$
    with override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.PBKDF2PasswordHasher"]):
        req.set_passcode("MyS3cr3tPass!")
        assert req.passcode_hash.startswith("pbkdf2_sha256$")
        assert req.check_passcode("MyS3cr3tPass!") is True
        assert req.check_passcode("WrongPass") is False


def test_archival_preservation_retrieval_mark_ready_cooldown(
    tenant_a,
    admin_user,
    document,
    archival_preservation_policy,
    archival_preservation_retrieval_request,
):
    fixed_now = timezone.now()

    # Uses policy.cooldown_days when package has a policy
    archival_preservation_policy.cooldown_days = 90
    archival_preservation_policy.save(update_fields=["cooldown_days"])
    req = archival_preservation_retrieval_request
    req.access_duration_hours = 48
    req.mark_ready(now=fixed_now)
    req.refresh_from_db()
    assert req.status == "ready"
    assert req.rehydrated_at == fixed_now
    assert req.ready_at == fixed_now
    assert req.re_archive_due_at == fixed_now + timedelta(hours=48)
    assert req.cooldown_until == fixed_now + timedelta(days=90)

    # Defaults to 120 days when package has no policy
    pkg_no_policy = _archival_preservation_make_package(tenant_a, document, admin_user, policy=None)
    req_default = ArchiveRetrievalRequest.objects.create(
        tenant=tenant_a,
        title="Default Cooldown",
        archival_package=pkg_no_policy,
        document=document,
        business_justification="No policy default cooldown test",
        access_duration_hours=72,
        requested_by=admin_user,
    )
    req_default.mark_ready(now=fixed_now)
    req_default.refresh_from_db()
    assert req_default.re_archive_due_at == fixed_now + timedelta(hours=72)
    assert req_default.cooldown_until == fixed_now + timedelta(days=120)


def test_archival_preservation_retrieval_is_grant_usable_guards(archival_preservation_grant_request):
    req = archival_preservation_grant_request
    assert req.is_grant_usable is True

    # Non-usable statuses
    for bad_status in ("rejected", "requested", "pending_approval", "expired", "cancelled", "revoked"):
        req.status = bad_status
        assert req.is_grant_usable is False, f"Expected is_grant_usable=False for status={bad_status}"
    req.status = "ready"
    assert req.is_grant_usable is True

    # Inactive flag
    req.is_grant_active = False
    assert req.is_grant_usable is False
    req.is_grant_active = True

    # Revoked timestamp
    req.revoked_at = timezone.now()
    assert req.is_grant_usable is False
    req.revoked_at = None

    # Expired grant
    orig_expiry = req.grant_expires_at
    req.grant_expires_at = timezone.now() - timedelta(minutes=1)
    assert req.is_grant_expired is True
    assert req.is_grant_usable is False
    req.grant_expires_at = orig_expiry

    # Exhausted download count
    req.download_count = req.max_downloads
    assert req.is_grant_exhausted is True
    assert req.is_grant_usable is False
    req.download_count = 0

    # Quarantined or destroyed package (C1)
    pkg = req.archival_package
    for bad_oais in ("quarantined", "destroyed"):
        pkg.oais_status = bad_oais
        pkg.save(update_fields=["oais_status"])
        req.archival_package.refresh_from_db()
        assert req.is_grant_usable is False, f"Expected is_grant_usable=False for package oais_status={bad_oais}"

    pkg.oais_status = "preserved_aip"
    pkg.save(update_fields=["oais_status"])
    req.archival_package.refresh_from_db()
    assert req.is_grant_usable is True


def test_archival_preservation_retrieval_issue_and_revoke_grant(
    admin_user,
    archival_preservation_grant_request,
):
    req = archival_preservation_grant_request
    old_token = req.access_token
    req.download_count = 2
    req.revoked_at = timezone.now()
    req.revoked_by = admin_user
    req.is_grant_active = False
    req.save(update_fields=["download_count", "revoked_at", "revoked_by", "is_grant_active"])

    req.issue_grant("RotatedPass2026!", duration_hours=24, max_downloads=10, allow_download=False)
    req.refresh_from_db()
    assert req.access_token != old_token
    assert req.download_count == 0
    assert req.max_downloads == 10
    assert req.allow_download is False
    assert req.is_grant_active is True
    assert req.revoked_at is None
    assert req.revoked_by is None
    assert req.check_passcode("RotatedPass2026!") is True
    assert req.check_passcode("StrongPasscode123!") is False
    assert req.is_grant_usable is True

    req.revoke_grant(admin_user)
    req.refresh_from_db()
    assert req.is_grant_active is False
    assert req.revoked_by == admin_user
    assert req.revoked_at is not None
    assert req.status == "revoked"
    assert req.is_grant_usable is False


def test_archival_preservation_retrieval_cross_tenant_and_mismatch(
    tenant_a,
    tenant_b,
    admin_user,
    document,
    archival_preservation_package,
    archival_preservation_tenant_b_bundle,
):
    vol_b = StorageVolume.objects.create(tenant=tenant_b, name="B Vol Ret", code="VOL-B-RET", base_path="/br")
    for field_name, foreign_obj in (
        ("archival_package", archival_preservation_tenant_b_bundle["package"]),
        ("document", archival_preservation_tenant_b_bundle["document"]),
        ("target_volume", vol_b),
    ):
        kwargs = {
            "tenant": tenant_a,
            "title": "Cross Tenant Ret",
            "archival_package": archival_preservation_package,
            "document": document,
            "business_justification": "Testing cross-tenant FK rejection",
            "requested_by": admin_user,
        }
        kwargs[field_name] = foreign_obj
        req = ArchiveRetrievalRequest(**kwargs)
        with pytest.raises(ValidationError) as exc_info:
            req.clean()
        assert field_name in exc_info.value.message_dict

    other_doc = _archival_preservation_make_doc(tenant_a, admin_user, title="Mismatch Doc")
    req_mismatch = ArchiveRetrievalRequest(
        tenant=tenant_a,
        title="Doc Mismatch Ret",
        archival_package=archival_preservation_package,
        document=other_doc,
        business_justification="Testing document mismatch",
        requested_by=admin_user,
    )
    with pytest.raises(ValidationError) as exc_mm:
        req_mismatch.clean()
    assert "document" in exc_mm.value.message_dict


def test_archival_preservation_retrieval_badges(archival_preservation_retrieval_request):
    req = archival_preservation_retrieval_request
    assert req.status_badge == "badge-slate"
    assert req.retrieval_tier_badge == "badge-info"
    assert req.request_type_badge == "badge-info"

    req.status = "revoked"
    req.retrieval_tier = "high_priority"
    req.request_type = "external_access_grant"
    assert req.status_badge == "badge-red"
    assert req.retrieval_tier_badge == "badge-red"
    assert req.request_type_badge == "badge-red"
