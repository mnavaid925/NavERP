import pytest
from django.urls import reverse

from apps.core.models import AuditLog
from apps.core.models.Integration import ApiCredential
from apps.documents.models.IntegrationEcosystem.DocumentApiApps import DocumentApiApp
from apps.documents.models.IntegrationEcosystem.DocumentExternalConnectors import (
    DocumentExternalConnector,
)
from apps.documents.models.IntegrationEcosystem.DocumentSyncJobs import DocumentSyncJob
from apps.documents.models.IntegrationEcosystem.ExternalRecordLinks import (
    ExternalRecordLink,
)


def _integration_ecosystem_create_connector(tenant, owner, suffix="1"):
    return DocumentExternalConnector.objects.create(
        tenant=tenant,
        name=f"Connector {suffix}",
        connector_family="erp",
        provider="sap",
        auth_mode="oauth2",
        sync_direction="bidirectional",
        status="connected",
        base_url="https://sap.example.com/odata",
        owner=owner,
    )


@pytest.mark.django_db
def test_integration_ecosystem_list_and_hub_views_render_200(
    client,
    admin_user,
    external_connector,
    external_record_link,
    document_sync_job,
    document_api_app,
    django_assert_max_num_queries,
):
    client.force_login(admin_user)

    with django_assert_max_num_queries(25):
        resp_hub = client.get(reverse("documents:integration_hub"))
    assert resp_hub.status_code == 200
    assert external_connector.number in resp_hub.content.decode()

    with django_assert_max_num_queries(25):
        resp_con = client.get(reverse("documents:external_connector_list"))
    assert resp_con.status_code == 200
    assert external_connector.number in resp_con.content.decode()

    with django_assert_max_num_queries(25):
        resp_lnk = client.get(reverse("documents:external_record_link_list"))
    assert resp_lnk.status_code == 200
    assert external_record_link.number in resp_lnk.content.decode()

    with django_assert_max_num_queries(25):
        resp_job = client.get(reverse("documents:document_sync_job_list"))
    assert resp_job.status_code == 200
    assert document_sync_job.number in resp_job.content.decode()

    with django_assert_max_num_queries(25):
        resp_app = client.get(reverse("documents:document_api_app_list"))
    assert resp_app.status_code == 200
    assert document_api_app.number in resp_app.content.decode()

    resp_exp = client.get(reverse("documents:document_api_explorer"))
    assert resp_exp.status_code == 200
    assert "GraphQL Schema Introspection" in resp_exp.content.decode()


@pytest.mark.django_db
def test_integration_ecosystem_list_filters_junk_params_and_pagination(
    client,
    admin_user,
    external_connector,
    external_record_link,
    document_sync_job,
    document_api_app,
):
    client.force_login(admin_user)

    assert (
        client.get(
            reverse("documents:external_connector_list")
            + f"?q={external_connector.number}&connector_family=erp&provider=sap&status=connected"
        ).status_code
        == 200
    )
    assert (
        client.get(
            reverse("documents:external_record_link_list")
            + "?external_system=sap&external_object_type=purchase_order&sync_status=linked"
        ).status_code
        == 200
    )
    assert (
        client.get(
            reverse("documents:document_sync_job_list")
            + "?connector=abc&job_type=delta_sync&status=queued&page=999"
        ).status_code
        == 200
    )
    assert (
        client.get(
            reverse("documents:document_api_app_list")
            + "?app_type=rest_client&environment=sandbox&status=sandbox_active&page=2"
        ).status_code
        == 200
    )


@pytest.mark.django_db
def test_integration_ecosystem_connector_crud_and_secret_actions(
    client, admin_user, tenant_a
):
    client.force_login(admin_user)

    resp_create = client.post(
        reverse("documents:external_connector_create"),
        data={
            "name": "NetSuite ERP Prod",
            "connector_family": "erp",
            "provider": "oracle_netsuite",
            "auth_mode": "oauth2",
            "sync_direction": "bidirectional",
            "status": "draft",
            "base_url": "https://netsuite.example.com/rest",
            "conflict_policy": "keep_newest",
            "config_json": "{}",
        },
    )
    assert resp_create.status_code == 302
    conn = DocumentExternalConnector.objects.get(tenant=tenant_a, name="NetSuite ERP Prod")
    assert AuditLog.objects.filter(tenant=tenant_a, action="create", object_id=str(conn.pk)).exists()

    # First detail render shows one-time secret, second render pops it
    resp_detail1 = client.get(reverse("documents:external_connector_detail", args=[conn.pk]))
    assert resp_detail1.status_code == 200
    assert "One-Time Credential Reveal" in resp_detail1.content.decode()
    resp_detail2 = client.get(reverse("documents:external_connector_detail", args=[conn.pk]))
    assert "One-Time Credential Reveal" not in resp_detail2.content.decode()

    resp_edit = client.post(
        reverse("documents:external_connector_edit", args=[conn.pk]),
        data={
            "name": "NetSuite ERP Updated",
            "connector_family": "erp",
            "provider": "oracle_netsuite",
            "auth_mode": "oauth2",
            "sync_direction": "bidirectional",
            "status": "connected",
            "base_url": "https://netsuite.example.com/rest",
            "conflict_policy": "dms_wins",
            "config_json": "{}",
        },
    )
    assert resp_edit.status_code == 302
    conn.refresh_from_db()
    assert conn.name == "NetSuite ERP Updated"

    resp_test = client.post(reverse("documents:external_connector_test_connection", args=[conn.pk]))
    assert resp_test.status_code == 302
    conn.refresh_from_db()
    assert conn.last_sync_status == "simulated_ok"

    old_prefix = conn.auth_secret_prefix
    resp_rot = client.post(reverse("documents:external_connector_rotate_secret", args=[conn.pk]))
    assert resp_rot.status_code == 302
    conn.refresh_from_db()
    assert conn.auth_secret != ""
    assert conn.auth_secret_prefix

    resp_del = client.post(reverse("documents:external_connector_delete", args=[conn.pk]))
    assert resp_del.status_code == 302
    assert not DocumentExternalConnector.objects.filter(pk=conn.pk).exists()


@pytest.mark.django_db
def test_integration_ecosystem_record_link_crud_and_sync_now(
    client, admin_user, tenant_a, external_connector, document
):
    client.force_login(admin_user)

    resp_create = client.post(
        reverse("documents:external_record_link_create"),
        data={
            "connector": external_connector.pk,
            "document": document.pk,
            "external_system": "salesforce",
            "external_object_type": "crm_opportunity",
            "external_record_id": "SFDC-9901",
            "external_record_label": "Enterprise Renewal",
            "external_url": "https://crm.example.com/opp/9901",
            "sync_direction": "bidirectional",
            "sync_status": "linked",
            "metadata_snapshot_json": "{}",
        },
    )
    assert resp_create.status_code == 302
    link = ExternalRecordLink.objects.get(tenant=tenant_a, external_record_id="SFDC-9901")
    assert AuditLog.objects.filter(tenant=tenant_a, action="create", object_id=str(link.pk)).exists()

    resp_sync = client.post(reverse("documents:external_record_link_sync_now", args=[link.pk]))
    assert resp_sync.status_code == 302
    link.refresh_from_db()
    assert link.sync_status == "synced"
    assert link.last_synced_at is not None

    resp_del = client.post(reverse("documents:external_record_link_delete", args=[link.pk]))
    assert resp_del.status_code == 302
    assert not ExternalRecordLink.objects.filter(pk=link.pk).exists()


@pytest.mark.django_db
def test_integration_ecosystem_sync_job_crud_run_and_terminal_guards(
    client, admin_user, tenant_a, external_connector
):
    client.force_login(admin_user)

    resp_create = client.post(
        reverse("documents:document_sync_job_create"),
        data={
            "connector": external_connector.pk,
            "job_type": "delta_sync",
            "direction": "bidirectional",
            "summary_json": "{}",
        },
    )
    assert resp_create.status_code == 302
    job = DocumentSyncJob.objects.filter(tenant=tenant_a).order_by("-pk").first()
    assert job.status == "queued"

    resp_run = client.post(reverse("documents:document_sync_job_run", args=[job.pk]))
    assert resp_run.status_code == 302
    job.refresh_from_db()
    assert job.status == "completed"
    first_completed_at = job.completed_at
    first_cursor = job.cursor_after

    # Terminal guard: re-running completed job does NOT mutate it
    resp_rerun = client.post(reverse("documents:document_sync_job_run", args=[job.pk]))
    assert resp_rerun.status_code == 302
    job.refresh_from_db()
    assert job.completed_at == first_completed_at
    assert job.cursor_after == first_cursor

    # Terminal guard: deleting completed job is blocked
    resp_del = client.post(reverse("documents:document_sync_job_delete", args=[job.pk]))
    assert resp_del.status_code == 302
    assert DocumentSyncJob.objects.filter(pk=job.pk).exists()


@pytest.mark.django_db
def test_integration_ecosystem_api_app_crud_and_rest_v1_endpoints(
    client, admin_user, tenant_a, document
):
    client.force_login(admin_user)

    resp_create = client.post(
        reverse("documents:document_api_app_create"),
        data={
            "name": "Partner GraphQL Client",
            "description": "Test app",
            "app_type": "graphql_client",
            "environment": "sandbox",
            "api_protocol": "graphql",
            "allowed_scopes": "documents.read",
            "cors_origins_json": '["https://app.example.com"]',
            "graphql_introspection_enabled": True,
            "sandbox_test_mode": True,
            "sandbox_watermark_enabled": True,
            "sdk_language": "python",
            "status": "sandbox_active",
            "sample_payload_json": "{}",
        },
    )
    assert resp_create.status_code == 302
    app = DocumentApiApp.objects.get(tenant=tenant_a, name="Partner GraphQL Client")

    resp_del = client.post(reverse("documents:document_api_app_delete", args=[app.pk]))
    assert resp_del.status_code == 302
    assert not DocumentApiApp.objects.filter(pk=app.pk).exists()

    # REST v1 endpoints with Bearer token
    cred, raw_key = ApiCredential.issue(
        tenant_a, "Views Test Key", scopes="documents.read", created_by=admin_user
    )
    anon = type(client)()
    resp_list = anon.get(
        reverse("documents:api_v1_documents_list"),
        HTTP_AUTHORIZATION=f"Bearer {raw_key}",
    )
    assert resp_list.status_code == 200
    assert resp_list.json()["count"] >= 1

    resp_detail = anon.get(
        reverse("documents:api_v1_document_detail", args=[document.pk]),
        HTTP_AUTHORIZATION=f"Bearer {raw_key}",
    )
    assert resp_detail.status_code == 200
    assert resp_detail.json()["number"] == document.number

    resp_404 = anon.get(
        reverse("documents:api_v1_document_detail", args=[999999]),
        HTTP_AUTHORIZATION=f"Bearer {raw_key}",
    )
    assert resp_404.status_code == 404
    assert resp_404.json() == {"error": "Document not found"}
