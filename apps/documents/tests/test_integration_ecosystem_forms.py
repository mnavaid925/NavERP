"""Form and validation unit tests for Sub-module 13.12: Integration & API Ecosystem.

Covers all 4 forms in apps/documents/forms/IntegrationEcosystem/:
1. System field exclusions (tenant, number, owner, linked_by, triggered_by,
   auth_secret, auth_secret_prefix, sync_cursor_token, last_sync_at,
   last_sync_status, status on DocumentSyncJobForm, last_request_at,
   request_count_30d, etc.).
2. tenant=None queryset isolation: all tenant-owned FK fields have .count() == 0.
3. Cross-tenant FK rejection (queryset scoping + reject_foreign) for tenant_b records.
4. Valid form submission & raw_auth_secret encryption on DocumentExternalConnectorForm
   (plus blank raw_auth_secret preserving the existing encrypted secret).
5. Negative/invalid inputs: SSRF URLs in base_url / external_url, invalid CORS
   origins in DocumentApiAppForm, and malformed/wrong-type JSON in JSONFields.
"""
import json
import pytest

from apps.core.models import (
    ApiCredential,
    ConnectorDefinition,
    MappingTemplate,
    Party,
    RateLimitPolicy,
    SyncSchedule,
)
from apps.documents.forms._common import reject_foreign
from apps.documents.forms.IntegrationEcosystem import (
    DocumentApiAppForm,
    DocumentExternalConnectorForm,
    DocumentSyncJobForm,
    ExternalRecordLinkForm,
)
from apps.documents.models import (
    Document,
    DocumentExternalConnector,
    DocumentFolder,
    DocumentProcessDefinition,
    DocumentVersion,
    DocumentWebhookTrigger,
    MetadataSchema,
)

pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# Module-level helpers (prefix _integration_ecosystem_*)
# ---------------------------------------------------------------------------

def _integration_ecosystem_connector_payload(**overrides):
    data = {
        "name": "NetSuite ERP Connector",
        "connector_family": "erp",
        "provider": "oracle_netsuite",
        "auth_mode": "oauth2",
        "sync_direction": "bidirectional",
        "status": "draft",
        "base_url": "https://rest.netsuite.example.com/v1",
        "inbound_email_alias": "netsuite-intake@dms.example.com",
        "remote_root_path": "/SuiteDocs/Finance",
        "conflict_policy": "keep_newest",
        "include_shared_drives": "on",
        "auto_ocr_on_capture": "on",
        "deduplicate_by_hash": "on",
        "is_sandbox": "on",
        "config_json": json.dumps({"page_size": 100}),
    }
    data.update(overrides)
    return data


def _integration_ecosystem_link_payload(document, **overrides):
    data = {
        "document": str(document.pk),
        "external_system": "netsuite",
        "external_object_type": "invoice",
        "external_record_id": "INV-2026-9901",
        "external_record_label": "NetSuite Invoice 9901",
        "external_url": "https://rest.netsuite.example.com/invoices/9901",
        "sync_direction": "bidirectional",
        "sync_status": "linked",
        "remote_etag": "etag-9901",
        "metadata_snapshot_json": json.dumps({"amount": "1250.00"}),
    }
    data.update(overrides)
    return data


def _integration_ecosystem_sync_job_payload(connector, **overrides):
    data = {
        "connector": str(connector.pk),
        "job_type": "delta_sync",
        "direction": "bidirectional",
        "summary_json": json.dumps({"initiated_from": "pytest"}),
    }
    data.update(overrides)
    return data


def _integration_ecosystem_api_app_payload(**overrides):
    data = {
        "name": "Partner Portal REST App",
        "description": "External partner portal integration.",
        "app_type": "rest_client",
        "environment": "sandbox",
        "api_protocol": "rest_v1",
        "allowed_scopes": "documents.read search.query",
        "cors_origins_json": json.dumps(["https://portal.example.com"]),
        "graphql_introspection_enabled": "on",
        "sandbox_test_mode": "on",
        "sandbox_watermark_enabled": "on",
        "sdk_language": "python",
        "status": "sandbox_active",
        "sample_payload_json": json.dumps({"query": "SOP"}),
    }
    data.update(overrides)
    return data


# ---------------------------------------------------------------------------
# 1. System field exclusions
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("form_cls", "excluded_fields"),
    [
        (
            DocumentExternalConnectorForm,
            (
                "tenant",
                "number",
                "owner",
                "auth_secret",
                "auth_secret_prefix",
                "sync_cursor_token",
                "last_sync_at",
                "last_sync_status",
                "created_at",
                "updated_at",
            ),
        ),
        (
            ExternalRecordLinkForm,
            (
                "tenant",
                "number",
                "linked_by",
                "remote_modified_at",
                "last_synced_at",
                "created_at",
                "updated_at",
            ),
        ),
        (
            DocumentSyncJobForm,
            (
                "tenant",
                "number",
                "status",
                "triggered_by",
                "started_at",
                "completed_at",
                "items_scanned",
                "items_created",
                "items_updated",
                "items_skipped",
                "conflicts_detected",
                "errors_count",
                "cursor_before",
                "cursor_after",
                "created_at",
                "updated_at",
            ),
        ),
        (
            DocumentApiAppForm,
            (
                "tenant",
                "number",
                "owner",
                "last_request_at",
                "request_count_30d",
                "created_at",
                "updated_at",
            ),
        ),
    ],
)
def test_integration_ecosystem_system_fields_excluded(form_cls, excluded_fields):
    form = form_cls(tenant=None)
    for field_name in excluded_fields:
        assert field_name not in form.fields, (
            f"{field_name!r} must not be exposed on {form_cls.__name__}"
        )


# ---------------------------------------------------------------------------
# 2. tenant=None queryset isolation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("form_cls", "fk_fields"),
    [
        (
            DocumentExternalConnectorForm,
            (
                "core_connector",
                "mapping_template",
                "default_folder",
                "default_schema",
                "on_ingest_process",
            ),
        ),
        (
            ExternalRecordLinkForm,
            ("connector", "document", "document_version", "party"),
        ),
        (
            DocumentSyncJobForm,
            ("connector", "core_schedule", "target_folder"),
        ),
        (
            DocumentApiAppForm,
            ("core_credential", "rate_limit_policy", "webhook_trigger"),
        ),
    ],
)
def test_integration_ecosystem_tenant_none_querysets_empty(
    form_cls,
    fk_fields,
    external_connector,
    document,
    document_version,
    document_folder,
    metadata_schema,
    process_definition,
    webhook_trigger,
):
    form = form_cls(tenant=None)
    for fk_name in fk_fields:
        assert form.fields[fk_name].queryset.count() == 0, (
            f"{form_cls.__name__}.{fk_name} must be empty when tenant=None"
        )


# ---------------------------------------------------------------------------
# 3. Cross-tenant FK rejection (queryset scoping + reject_foreign)
# ---------------------------------------------------------------------------

def test_integration_ecosystem_connector_form_rejects_foreign_fks(
    tenant_a,
    tenant_b,
    admin_b,
    document_folder,
    metadata_schema,
    process_definition,
):
    foreign_folder = DocumentFolder.objects.create(
        tenant=tenant_b,
        name="Tenant B Folder",
        slug="tenant-b-folder",
        owner=admin_b,
        is_active=True,
    )
    foreign_schema = MetadataSchema.objects.create(
        tenant=tenant_b,
        name="Tenant B Schema",
        code="TB_SCHEMA",
        target_type="contract",
        created_by=admin_b,
        is_active=True,
    )
    foreign_process = DocumentProcessDefinition.objects.create(
        tenant=tenant_b,
        name="Tenant B Process",
        code="TB-PROC-01",
        owner=admin_b,
        status="published",
        is_active=True,
    )
    foreign_core_conn = ConnectorDefinition.objects.create(
        tenant=tenant_b,
        name="Tenant B Core Connector",
        category="erp",
    )
    foreign_mapping = MappingTemplate.objects.create(
        tenant=tenant_b,
        name="Tenant B Mapping",
        direction="inbound",
    )

    # POSTing foreign PKs fails ModelChoiceField validation
    for field_name, foreign_obj in (
        ("default_folder", foreign_folder),
        ("default_schema", foreign_schema),
        ("on_ingest_process", foreign_process),
        ("core_connector", foreign_core_conn),
        ("mapping_template", foreign_mapping),
    ):
        form = DocumentExternalConnectorForm(
            data=_integration_ecosystem_connector_payload(**{field_name: str(foreign_obj.pk)}),
            tenant=tenant_a,
        )
        assert not form.is_valid()
        assert field_name in form.errors

    # Direct reject_foreign check adds "That record belongs to another workspace."
    form_a = DocumentExternalConnectorForm(data={}, tenant=tenant_a)
    form_a.cleaned_data = {}
    cleaned = {
        "core_connector": foreign_core_conn,
        "mapping_template": foreign_mapping,
        "default_folder": foreign_folder,
        "default_schema": foreign_schema,
        "on_ingest_process": foreign_process,
    }
    reject_foreign(
        form_a,
        cleaned,
        ["core_connector", "mapping_template", "default_folder", "default_schema", "on_ingest_process"],
    )
    for field_name in cleaned:
        assert "That record belongs to another workspace." in form_a.errors[field_name]


def test_integration_ecosystem_record_link_form_rejects_foreign_fks(
    tenant_a,
    tenant_b,
    admin_b,
    document,
):
    foreign_doc = Document.objects.create(
        tenant=tenant_b,
        title="Tenant B Secret Doc",
        document_type="contract",
        classification="confidential",
        status="published",
        owner=admin_b,
    )
    foreign_ver = DocumentVersion.objects.create(
        tenant=tenant_b,
        document=foreign_doc,
        version_label="1.0.0",
        major_number=1,
        minor_number=0,
        patch_number=0,
        author=admin_b,
    )
    foreign_conn = DocumentExternalConnector.objects.create(
        tenant=tenant_b,
        name="Tenant B Connector",
        owner=admin_b,
    )
    foreign_party = Party.objects.create(
        tenant=tenant_b,
        name="Tenant B Vendor",
    )

    for field_name, foreign_obj in (
        ("connector", foreign_conn),
        ("document", foreign_doc),
        ("document_version", foreign_ver),
        ("party", foreign_party),
    ):
        doc_arg = foreign_doc if field_name == "document" else document
        extra = {} if field_name == "document" else {field_name: str(foreign_obj.pk)}
        form = ExternalRecordLinkForm(
            data=_integration_ecosystem_link_payload(doc_arg, **extra),
            tenant=tenant_a,
        )
        assert not form.is_valid()
        assert field_name in form.errors

    form_a = ExternalRecordLinkForm(data={}, tenant=tenant_a)
    form_a.cleaned_data = {}
    cleaned = {
        "connector": foreign_conn,
        "document": foreign_doc,
        "document_version": foreign_ver,
        "party": foreign_party,
    }
    reject_foreign(form_a, cleaned, ["connector", "document", "document_version", "party"])
    for field_name in cleaned:
        assert "That record belongs to another workspace." in form_a.errors[field_name]


def test_integration_ecosystem_sync_job_form_rejects_foreign_fks(
    tenant_a,
    tenant_b,
    admin_b,
    external_connector,
):
    foreign_conn = DocumentExternalConnector.objects.create(
        tenant=tenant_b,
        name="Tenant B Sync Connector",
        owner=admin_b,
    )
    foreign_schedule = SyncSchedule.objects.create(
        tenant=tenant_b,
        name="Tenant B Schedule",
        entity_label="documents.Document",
    )
    foreign_folder = DocumentFolder.objects.create(
        tenant=tenant_b,
        name="Tenant B Target Folder",
        slug="tenant-b-target-folder",
        owner=admin_b,
        is_active=True,
    )

    for field_name, foreign_obj in (
        ("connector", foreign_conn),
        ("core_schedule", foreign_schedule),
        ("target_folder", foreign_folder),
    ):
        conn_arg = foreign_conn if field_name == "connector" else external_connector
        extra = {} if field_name == "connector" else {field_name: str(foreign_obj.pk)}
        form = DocumentSyncJobForm(
            data=_integration_ecosystem_sync_job_payload(conn_arg, **extra),
            tenant=tenant_a,
        )
        assert not form.is_valid()
        assert field_name in form.errors

    form_a = DocumentSyncJobForm(data={}, tenant=tenant_a)
    form_a.cleaned_data = {}
    cleaned = {
        "connector": foreign_conn,
        "core_schedule": foreign_schedule,
        "target_folder": foreign_folder,
    }
    reject_foreign(form_a, cleaned, ["connector", "core_schedule", "target_folder"])
    for field_name in cleaned:
        assert "That record belongs to another workspace." in form_a.errors[field_name]


def test_integration_ecosystem_api_app_form_rejects_foreign_fks(
    tenant_a,
    tenant_b,
    admin_b,
):
    foreign_cred, _ = ApiCredential.issue(tenant_b, label="Tenant B API Key")
    foreign_rate = RateLimitPolicy.objects.create(
        tenant=tenant_b,
        name="Tenant B Rate Limit",
        max_requests=500,
        window="hour",
    )
    foreign_hook = DocumentWebhookTrigger.objects.create(
        tenant=tenant_b,
        name="Tenant B Webhook",
        trigger_event="process.completed",
        target_url="https://hooks.tenant-b.example/dms",
        owner=admin_b,
    )

    for field_name, foreign_obj in (
        ("core_credential", foreign_cred),
        ("rate_limit_policy", foreign_rate),
        ("webhook_trigger", foreign_hook),
    ):
        form = DocumentApiAppForm(
            data=_integration_ecosystem_api_app_payload(**{field_name: str(foreign_obj.pk)}),
            tenant=tenant_a,
        )
        assert not form.is_valid()
        assert field_name in form.errors

    form_a = DocumentApiAppForm(data={}, tenant=tenant_a)
    form_a.cleaned_data = {}
    cleaned = {
        "core_credential": foreign_cred,
        "rate_limit_policy": foreign_rate,
        "webhook_trigger": foreign_hook,
    }
    reject_foreign(form_a, cleaned, ["core_credential", "rate_limit_policy", "webhook_trigger"])
    for field_name in cleaned:
        assert "That record belongs to another workspace." in form_a.errors[field_name]


# ---------------------------------------------------------------------------
# 4. Valid submission & raw_auth_secret encryption lifecycle
# ---------------------------------------------------------------------------

def test_integration_ecosystem_connector_form_valid_and_secret_encryption(
    tenant_a,
    admin_user,
    document_folder,
):
    raw_secret = "oauth-secret-token-987654"
    form = DocumentExternalConnectorForm(
        data=_integration_ecosystem_connector_payload(
            default_folder=str(document_folder.pk),
            raw_auth_secret=raw_secret,
        ),
        tenant=tenant_a,
    )
    assert form.is_valid(), form.errors
    obj = form.save(commit=False)
    obj.owner = admin_user
    obj.save()

    assert obj.pk is not None
    assert obj.tenant == tenant_a
    assert obj.number.startswith("DCON-")
    assert obj.auth_secret != raw_secret
    assert obj.auth_secret_prefix == raw_secret[:8]
    assert obj.get_auth_secret() == raw_secret


def test_integration_ecosystem_connector_form_blank_secret_preserves_existing(
    tenant_a,
    external_connector,
):
    original_encrypted = external_connector.auth_secret
    original_prefix = external_connector.auth_secret_prefix
    original_plain = external_connector.get_auth_secret()
    assert original_plain

    form = DocumentExternalConnectorForm(
        data=_integration_ecosystem_connector_payload(
            name="Updated SAP Connector",
            raw_auth_secret="",
        ),
        instance=external_connector,
        tenant=tenant_a,
    )
    assert form.is_valid(), form.errors
    updated = form.save()

    assert updated.name == "Updated SAP Connector"
    assert updated.auth_secret == original_encrypted
    assert updated.auth_secret_prefix == original_prefix
    assert updated.get_auth_secret() == original_plain


def test_integration_ecosystem_connector_form_nonblank_secret_rotates(
    tenant_a,
    external_connector,
):
    new_secret = "rotated-secret-value-2026"
    form = DocumentExternalConnectorForm(
        data=_integration_ecosystem_connector_payload(
            name=external_connector.name,
            raw_auth_secret=new_secret,
        ),
        instance=external_connector,
        tenant=tenant_a,
    )
    assert form.is_valid(), form.errors
    updated = form.save()

    assert updated.auth_secret_prefix == new_secret[:8]
    assert updated.get_auth_secret() == new_secret


def test_integration_ecosystem_other_forms_valid_submission(
    tenant_a,
    admin_user,
    external_connector,
    document,
    document_version,
    document_folder,
    webhook_trigger,
):
    link_form = ExternalRecordLinkForm(
        data=_integration_ecosystem_link_payload(
            document,
            connector=str(external_connector.pk),
            document_version=str(document_version.pk),
        ),
        tenant=tenant_a,
    )
    assert link_form.is_valid(), link_form.errors
    link = link_form.save(commit=False)
    link.linked_by = admin_user
    link.save()
    assert link.number.startswith("DERL-")

    job_form = DocumentSyncJobForm(
        data=_integration_ecosystem_sync_job_payload(
            external_connector,
            target_folder=str(document_folder.pk),
        ),
        tenant=tenant_a,
    )
    assert job_form.is_valid(), job_form.errors
    job = job_form.save(commit=False)
    job.triggered_by = admin_user
    job.save()
    assert job.number.startswith("DSYJ-")
    assert job.status == "queued"

    app_form = DocumentApiAppForm(
        data=_integration_ecosystem_api_app_payload(
            webhook_trigger=str(webhook_trigger.pk),
        ),
        tenant=tenant_a,
    )
    assert app_form.is_valid(), app_form.errors
    app = app_form.save(commit=False)
    app.owner = admin_user
    app.save()
    assert app.number.startswith("DAPP-")


def test_integration_ecosystem_record_link_form_rejects_mismatched_version(
    tenant_a,
    admin_user,
    document,
    target_document,
):
    other_version = DocumentVersion.objects.create(
        tenant=tenant_a,
        document=target_document,
        version_label="2.0.0",
        major_number=2,
        minor_number=0,
        patch_number=0,
        author=admin_user,
    )
    form = ExternalRecordLinkForm(
        data=_integration_ecosystem_link_payload(
            document,
            document_version=str(other_version.pk),
        ),
        tenant=tenant_a,
    )
    assert not form.is_valid()
    assert "document_version" in form.errors


# ---------------------------------------------------------------------------
# 5. Negative / invalid inputs (SSRF URLs, CORS origins, JSONFields)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_url",
    [
        "http://127.0.0.1:8080/api",
        "http://localhost/internal",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/odata",
        "ftp://files.example.com/export",
    ],
)
def test_integration_ecosystem_ssrf_urls_rejected(tenant_a, document, bad_url):
    conn_form = DocumentExternalConnectorForm(
        data=_integration_ecosystem_connector_payload(base_url=bad_url),
        tenant=tenant_a,
    )
    assert not conn_form.is_valid()

    link_form = ExternalRecordLinkForm(
        data=_integration_ecosystem_link_payload(document, external_url=bad_url),
        tenant=tenant_a,
    )
    assert not link_form.is_valid()


@pytest.mark.parametrize(
    "bad_cors",
    [
        '["*"]',
        '["https://*.example.com"]',
        '["ftp://portal.example.com"]',
        '["not-a-url"]',
        '{"origin": "https://portal.example.com"}',
        "{malformed-json",
    ],
)
def test_integration_ecosystem_api_app_invalid_cors_origins_rejected(tenant_a, bad_cors):
    form = DocumentApiAppForm(
        data=_integration_ecosystem_api_app_payload(cors_origins_json=bad_cors),
        tenant=tenant_a,
    )
    assert not form.is_valid()
    assert "cors_origins_json" in form.errors


@pytest.mark.parametrize("bad_json", ["{bad-json", "[1, 2, 3]"])
def test_integration_ecosystem_invalid_json_fields_rejected(
    tenant_a,
    external_connector,
    document,
    bad_json,
):
    conn_form = DocumentExternalConnectorForm(
        data=_integration_ecosystem_connector_payload(config_json=bad_json),
        tenant=tenant_a,
    )
    assert not conn_form.is_valid()
    assert "config_json" in conn_form.errors

    link_form = ExternalRecordLinkForm(
        data=_integration_ecosystem_link_payload(document, metadata_snapshot_json=bad_json),
        tenant=tenant_a,
    )
    assert not link_form.is_valid()
    assert "metadata_snapshot_json" in link_form.errors

    job_form = DocumentSyncJobForm(
        data=_integration_ecosystem_sync_job_payload(external_connector, summary_json=bad_json),
        tenant=tenant_a,
    )
    assert not job_form.is_valid()
    assert "summary_json" in job_form.errors

    app_form = DocumentApiAppForm(
        data=_integration_ecosystem_api_app_payload(sample_payload_json=bad_json),
        tenant=tenant_a,
    )
    assert not app_form.is_valid()
    assert "sample_payload_json" in app_form.errors
