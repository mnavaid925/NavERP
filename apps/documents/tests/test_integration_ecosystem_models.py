"""Model unit tests for Sub-module 13.12: Integration & API Ecosystem.

Covers all four models in apps/documents/models/IntegrationEcosystem/:
1. Auto-numbering (DCON-, DERL-, DSYJ-, DAPP-) and __str__ representations.
2. DocumentExternalConnector: encrypted auth_secret lifecycle, masked_secret,
   mark_sync_tested(), status_badge/family_badge, clean() SSRF & config_json checks.
3. ExternalRecordLink: clean() SSRF & document_version mismatch checks,
   tenant-scoped UniqueConstraint, mark_synced(), and sync_status_badge.
4. DocumentSyncJob: execute_simulated_run() (standard, dry_run, partial_success),
   connector cursor/status propagation, and clean() summary_json check.
5. DocumentApiApp: clean() CORS origin validation, build_sdk_snippets() with/without
   core_credential, and status_badge/environment_badge.
"""
import pytest

from django.core.exceptions import ValidationError
from django.db import IntegrityError

from apps.core.models import ApiCredential
from apps.documents.models import (
    Document,
    DocumentApiApp,
    DocumentExternalConnector,
    DocumentSyncJob,
    DocumentVersion,
    ExternalRecordLink,
)


pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# Module-level helpers (prefix _integration_ecosystem_*)
# ---------------------------------------------------------------------------

def _integration_ecosystem_make_document(tenant, owner, title="Secondary Policy"):
    """Create a minimal Document in the given tenant."""
    return Document.objects.create(
        tenant=tenant,
        title=title,
        document_type="sop",
        classification="internal",
        status="published",
        owner=owner,
    )


def _integration_ecosystem_make_connector(tenant, owner, name="Draft Connector", status="draft"):
    """Create a minimal DocumentExternalConnector in the given tenant."""
    return DocumentExternalConnector.objects.create(
        tenant=tenant,
        name=name,
        connector_family="cloud_storage",
        provider="google_drive",
        auth_mode="oauth2",
        sync_direction="bidirectional",
        status=status,
        base_url="https://www.googleapis.com/drive/v3",
        conflict_policy="keep_newest",
        owner=owner,
    )


# ---------------------------------------------------------------------------
# 1. Auto-numbering & __str__ representations
# ---------------------------------------------------------------------------

def test_integration_ecosystem_auto_numbering_and_str(
    external_connector,
    external_record_link,
    document_sync_job,
    document_api_app,
):
    assert external_connector.number.startswith("DCON-")
    assert str(external_connector) == f"{external_connector.number} — {external_connector.name}"

    assert external_record_link.number.startswith("DERL-")
    assert str(external_record_link) == (
        f"{external_record_link.number} — "
        f"{external_record_link.external_system}:{external_record_link.external_record_id}"
    )

    assert document_sync_job.number.startswith("DSYJ-")
    assert str(document_sync_job) == (
        f"{document_sync_job.number} — "
        f"{document_sync_job.connector.name} ({document_sync_job.get_job_type_display()})"
    )

    assert document_api_app.number.startswith("DAPP-")
    assert str(document_api_app) == (
        f"{document_api_app.number} — "
        f"{document_api_app.name} ({document_api_app.get_environment_display()})"
    )


# ---------------------------------------------------------------------------
# 2. DocumentExternalConnector
# ---------------------------------------------------------------------------

def test_integration_ecosystem_connector_secret_lifecycle(tenant_a, admin_user):
    conn = _integration_ecosystem_make_connector(tenant_a, admin_user)
    assert conn.get_auth_secret() == ""
    assert conn.masked_secret == "Not configured"

    conn.set_auth_secret("super-secret-oauth-token-123")
    assert conn.auth_secret != "super-secret-oauth-token-123"
    assert conn.auth_secret_prefix == "super-se"
    assert conn.get_auth_secret() == "super-secret-oauth-token-123"
    assert conn.masked_secret == "super-se••••••••••••"

    generated = conn.generate_auth_secret()
    assert len(generated) == 48
    assert conn.auth_secret_prefix == generated[:8]
    assert conn.get_auth_secret() == generated
    assert conn.masked_secret == f"{generated[:8]}••••••••••••"

    conn.set_auth_secret("")
    assert conn.auth_secret == ""
    assert conn.auth_secret_prefix == ""
    assert conn.get_auth_secret() == ""
    assert conn.masked_secret == "Not configured"


def test_integration_ecosystem_connector_mark_sync_tested_and_badges(tenant_a, admin_user):
    conn = _integration_ecosystem_make_connector(tenant_a, admin_user, status="draft")
    assert conn.status_badge == "badge-slate"
    assert conn.family_badge == "badge-info"

    conn.mark_sync_tested()
    assert conn.last_sync_at is not None
    assert conn.last_sync_status == "simulated_ok"
    assert conn.status == "connected"
    assert conn.status_badge == "badge-green"

    conn.status = "paused"
    conn.mark_sync_tested(status_label="manual_ping")
    assert conn.last_sync_status == "manual_ping"
    assert conn.status == "paused"
    assert conn.status_badge == "badge-amber"

    conn.status = "unknown_status"
    conn.connector_family = "unknown_family"
    assert conn.status_badge == "badge-slate"
    assert conn.family_badge == "badge-slate"


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://127.0.0.1",
        "http://127.0.0.1:8080/api",
        "http://169.254.169.254/latest/meta-data",
    ],
)
def test_integration_ecosystem_connector_clean_rejects_ssrf_urls(external_connector, bad_url):
    external_connector.base_url = bad_url
    with pytest.raises(ValidationError):
        external_connector.clean()


def test_integration_ecosystem_connector_clean_rejects_non_dict_config(external_connector):
    external_connector.config_json = ["not", "a", "dict"]
    with pytest.raises(ValidationError) as exc_info:
        external_connector.clean()
    assert "config_json" in exc_info.value.message_dict

    external_connector.config_json = {"timeout": 30}
    external_connector.clean()


# ---------------------------------------------------------------------------
# 3. ExternalRecordLink
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_url",
    [
        "http://127.0.0.1/internal",
        "http://169.254.169.254/latest/meta-data",
    ],
)
def test_integration_ecosystem_record_link_clean_rejects_ssrf_url(external_record_link, bad_url):
    external_record_link.external_url = bad_url
    with pytest.raises(ValidationError):
        external_record_link.clean()


def test_integration_ecosystem_record_link_clean_rejects_version_mismatch(
    tenant_a,
    admin_user,
    external_record_link,
):
    other_doc = _integration_ecosystem_make_document(tenant_a, admin_user, title="Other Contract")
    other_version = DocumentVersion.objects.create(
        tenant=tenant_a,
        document=other_doc,
        version_label="1.0.0",
        major_number=1,
        minor_number=0,
        patch_number=0,
        version_type="major",
        status="approved",
        is_official=True,
        author=admin_user,
    )

    external_record_link.document_version = other_version
    with pytest.raises(ValidationError) as exc_info:
        external_record_link.clean()
    assert "document_version" in exc_info.value.message_dict


def test_integration_ecosystem_record_link_unique_constraint(
    tenant_a,
    tenant_b,
    admin_user,
    external_record_link,
    document,
):
    with pytest.raises(IntegrityError):
        ExternalRecordLink.objects.create(
            tenant=tenant_a,
            document=document,
            external_system=external_record_link.external_system,
            external_object_type=external_record_link.external_object_type,
            external_record_id=external_record_link.external_record_id,
            linked_by=admin_user,
        )

    other_tenant_doc = _integration_ecosystem_make_document(tenant_b, admin_user, title="Tenant B Doc")
    other_link = ExternalRecordLink.objects.create(
        tenant=tenant_b,
        document=other_tenant_doc,
        external_system=external_record_link.external_system,
        external_object_type=external_record_link.external_object_type,
        external_record_id=external_record_link.external_record_id,
        linked_by=admin_user,
    )
    assert other_link.pk is not None


def test_integration_ecosystem_record_link_mark_synced_and_badge(external_record_link):
    assert external_record_link.sync_status == "linked"
    assert external_record_link.sync_status_badge == "badge-info"
    assert external_record_link.last_synced_at is None

    external_record_link.mark_synced()
    assert external_record_link.sync_status == "synced"
    assert external_record_link.last_synced_at is not None
    assert external_record_link.sync_status_badge == "badge-green"

    external_record_link.sync_status = "conflict"
    assert external_record_link.sync_status_badge == "badge-red"

    external_record_link.sync_status = "unknown"
    assert external_record_link.sync_status_badge == "badge-slate"


# ---------------------------------------------------------------------------
# 4. DocumentSyncJob
# ---------------------------------------------------------------------------

def test_integration_ecosystem_sync_job_execute_simulated_run(tenant_a, admin_user):
    conn = _integration_ecosystem_make_connector(tenant_a, admin_user, status="draft")
    job = DocumentSyncJob.objects.create(
        tenant=tenant_a,
        connector=conn,
        job_type="delta_sync",
        direction="bidirectional",
        status="queued",
        triggered_by=admin_user,
    )

    job.execute_simulated_run()
    job.refresh_from_db()
    conn.refresh_from_db()

    assert job.started_at is not None
    assert job.completed_at is not None
    assert job.cursor_before == "initial"
    assert job.cursor_after.startswith("cur_")
    assert job.items_scanned == 12
    assert job.items_created == 4
    assert job.items_updated == 3
    assert job.items_skipped == 5
    assert job.status == "completed"
    assert job.status_badge == "badge-green"
    assert job.summary_json["mode"] == "simulated_local"
    assert job.summary_json["conflict_policy"] == conn.conflict_policy

    assert conn.sync_cursor_token == job.cursor_after
    assert conn.last_sync_at is not None
    assert conn.last_sync_status == "completed"
    assert conn.status == "connected"


def test_integration_ecosystem_sync_job_dry_run_and_partial_success(
    tenant_a,
    admin_user,
    external_connector,
):
    dry_job = DocumentSyncJob.objects.create(
        tenant=tenant_a,
        connector=external_connector,
        job_type="dry_run",
        direction="inbound",
        status="queued",
        triggered_by=admin_user,
    )
    dry_job.execute_simulated_run()
    dry_job.refresh_from_db()

    assert dry_job.items_scanned == 12
    assert dry_job.items_created == 0
    assert dry_job.items_updated == 0
    assert dry_job.items_skipped == 12
    assert dry_job.status == "completed"
    assert dry_job.summary_json["mode"] == "dry_run"

    err_job = DocumentSyncJob.objects.create(
        tenant=tenant_a,
        connector=external_connector,
        job_type="delta_sync",
        direction="outbound",
        status="queued",
        errors_count=2,
        triggered_by=admin_user,
    )
    err_job.execute_simulated_run()
    err_job.refresh_from_db()
    assert err_job.status == "partial_success"
    assert err_job.status_badge == "badge-amber"


def test_integration_ecosystem_sync_job_clean_rejects_non_dict_summary(document_sync_job):
    document_sync_job.summary_json = ["invalid"]
    with pytest.raises(ValidationError) as exc_info:
        document_sync_job.clean()
    assert "summary_json" in exc_info.value.message_dict

    document_sync_job.summary_json = {"notes": "ok"}
    document_sync_job.clean()


# ---------------------------------------------------------------------------
# 5. DocumentApiApp
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_origins",
    [
        ["*"],
        ["https://*.example.com"],
        ["javascript:alert(1)"],
        ["ftp://files.example.com"],
        [""],
        "https://portal.example.com",
        {"origin": "https://portal.example.com"},
    ],
)
def test_integration_ecosystem_api_app_clean_rejects_invalid_cors(document_api_app, bad_origins):
    document_api_app.cors_origins_json = bad_origins
    with pytest.raises(ValidationError) as exc_info:
        document_api_app.clean()
    assert "cors_origins_json" in exc_info.value.message_dict


def test_integration_ecosystem_api_app_clean_accepts_valid_cors(document_api_app):
    document_api_app.cors_origins_json = ["https://portal.example.com", "http://localhost:3000"]
    document_api_app.clean()


def test_integration_ecosystem_api_app_build_sdk_snippets_with_and_without_credential(
    tenant_a,
    document_api_app,
):
    snippets_no_cred = document_api_app.build_sdk_snippets(base_url="https://dms.naverp.test/")
    assert set(snippets_no_cred.keys()) == {"curl", "python", "typescript"}
    for snippet in snippets_no_cred.values():
        assert "https://dms.naverp.test/documents/integrations/api/v1/documents/" in snippet
        assert "Bearer nvr_...<YOUR_SECRET>" in snippet

    cred, _plaintext = ApiCredential.issue(
        tenant=tenant_a,
        label="Portal REST Key",
        scopes="documents.read",
    )
    document_api_app.core_credential = cred
    snippets_with_cred = document_api_app.build_sdk_snippets(base_url="https://dms.naverp.test")
    for snippet in snippets_with_cred.values():
        assert f"Bearer {cred.prefix}<YOUR_SECRET>" in snippet


def test_integration_ecosystem_api_app_badges(document_api_app):
    assert document_api_app.status == "sandbox_active"
    assert document_api_app.status_badge == "badge-info"
    assert document_api_app.environment == "sandbox"
    assert document_api_app.environment_badge == "badge-amber"

    document_api_app.status = "live"
    document_api_app.environment = "production"
    assert document_api_app.status_badge == "badge-green"
    assert document_api_app.environment_badge == "badge-green"

    document_api_app.status = "unknown"
    document_api_app.environment = "unknown"
    assert document_api_app.status_badge == "badge-slate"
    assert document_api_app.environment_badge == "badge-slate"
