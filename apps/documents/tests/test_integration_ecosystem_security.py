import pytest
from django.core.cache import cache
from django.urls import reverse

from apps.core.models.Integration import ApiCredential, RateLimitPolicy
from apps.documents.models.IntegrationEcosystem.DocumentApiApps import DocumentApiApp
from apps.documents.models.IntegrationEcosystem.DocumentExternalConnectors import (
    DocumentExternalConnector,
)
from apps.documents.models.IntegrationEcosystem.DocumentSyncJobs import DocumentSyncJob
from apps.documents.models.IntegrationEcosystem.ExternalRecordLinks import (
    ExternalRecordLink,
)
from apps.documents.models.VersionControl.Documents import Document


@pytest.mark.django_db
def test_integration_ecosystem_unauthenticated_access_blocked(
    client, external_connector, external_record_link, document_sync_job, document_api_app
):
    protected_urls = [
        reverse("documents:integration_hub"),
        reverse("documents:external_connector_list"),
        reverse("documents:external_connector_detail", args=[external_connector.pk]),
        reverse("documents:external_record_link_list"),
        reverse("documents:external_record_link_detail", args=[external_record_link.pk]),
        reverse("documents:document_sync_job_list"),
        reverse("documents:document_sync_job_detail", args=[document_sync_job.pk]),
        reverse("documents:document_api_app_list"),
        reverse("documents:document_api_app_detail", args=[document_api_app.pk]),
        reverse("documents:document_api_explorer"),
    ]
    for url in protected_urls:
        resp = client.get(url)
        assert resp.status_code == 302

    assert client.get(reverse("documents:api_v1_documents_list")).status_code == 401
    assert client.get(reverse("documents:api_v1_document_detail", args=[1])).status_code == 401


@pytest.mark.django_db
def test_integration_ecosystem_rbac_tenant_admin_required(
    client,
    member_user,
    external_connector,
    external_record_link,
    document_sync_job,
    document_api_app,
):
    client.force_login(member_user)

    # Non-admin member gets 403 on admin-only GET/POST routes
    admin_get_urls = [
        reverse("documents:external_connector_create"),
        reverse("documents:external_connector_edit", args=[external_connector.pk]),
        reverse("documents:document_sync_job_create"),
        reverse("documents:document_sync_job_edit", args=[document_sync_job.pk]),
        reverse("documents:document_api_app_create"),
        reverse("documents:document_api_app_edit", args=[document_api_app.pk]),
    ]
    for url in admin_get_urls:
        assert client.get(url).status_code == 403

    admin_post_urls = [
        reverse("documents:external_connector_delete", args=[external_connector.pk]),
        reverse("documents:external_connector_test_connection", args=[external_connector.pk]),
        reverse("documents:external_connector_rotate_secret", args=[external_connector.pk]),
        reverse("documents:external_record_link_delete", args=[external_record_link.pk]),
        reverse("documents:document_sync_job_delete", args=[document_sync_job.pk]),
        reverse("documents:document_sync_job_run", args=[document_sync_job.pk]),
        reverse("documents:document_api_app_delete", args=[document_api_app.pk]),
    ]
    for url in admin_post_urls:
        assert client.post(url).status_code == 403


@pytest.mark.django_db
def test_integration_ecosystem_cross_tenant_idor_returns_404(
    client, admin_user, tenant_b, admin_b
):
    doc_b = Document.objects.create(
        tenant=tenant_b,
        title="Tenant B Confidential Doc",
        document_type="contract",
        classification="confidential",
        owner=admin_b,
    )
    conn_b = DocumentExternalConnector.objects.create(
        tenant=tenant_b,
        name="Tenant B Connector",
        connector_family="erp",
        provider="sap",
        owner=admin_b,
    )
    link_b = ExternalRecordLink.objects.create(
        tenant=tenant_b,
        connector=conn_b,
        document=doc_b,
        external_system="sap",
        external_object_type="purchase_order",
        external_record_id="PO-B-1",
        linked_by=admin_b,
    )
    job_b = DocumentSyncJob.objects.create(
        tenant=tenant_b,
        connector=conn_b,
        job_type="delta_sync",
        triggered_by=admin_b,
    )
    app_b = DocumentApiApp.objects.create(
        tenant=tenant_b,
        name="Tenant B API App",
        owner=admin_b,
    )

    client.force_login(admin_user)

    for url in [
        reverse("documents:external_connector_detail", args=[conn_b.pk]),
        reverse("documents:external_connector_edit", args=[conn_b.pk]),
        reverse("documents:external_record_link_detail", args=[link_b.pk]),
        reverse("documents:external_record_link_edit", args=[link_b.pk]),
        reverse("documents:document_sync_job_detail", args=[job_b.pk]),
        reverse("documents:document_sync_job_edit", args=[job_b.pk]),
        reverse("documents:document_api_app_detail", args=[app_b.pk]),
        reverse("documents:document_api_app_edit", args=[app_b.pk]),
    ]:
        assert client.get(url).status_code == 404

    for url in [
        reverse("documents:external_connector_delete", args=[conn_b.pk]),
        reverse("documents:external_connector_test_connection", args=[conn_b.pk]),
        reverse("documents:external_connector_rotate_secret", args=[conn_b.pk]),
        reverse("documents:external_record_link_delete", args=[link_b.pk]),
        reverse("documents:external_record_link_sync_now", args=[link_b.pk]),
        reverse("documents:document_sync_job_delete", args=[job_b.pk]),
        reverse("documents:document_sync_job_run", args=[job_b.pk]),
        reverse("documents:document_api_app_delete", args=[app_b.pk]),
    ]:
        assert client.post(url).status_code == 404


@pytest.mark.django_db
def test_integration_ecosystem_api_scopes_idor_and_rate_limit(
    client, tenant_a, tenant_b, admin_user, admin_b
):
    doc_b = Document.objects.create(
        tenant=tenant_b,
        title="Tenant B Secret Doc",
        document_type="policy",
        classification="restricted",
        owner=admin_b,
    )

    # Token without documents.read -> 403
    cred_no_scope, key_no_scope = ApiCredential.issue(
        tenant_a, "No Read Scope", scopes="search.query", created_by=admin_user
    )
    resp_403 = client.get(
        reverse("documents:api_v1_documents_list"),
        HTTP_AUTHORIZATION=f"Bearer {key_no_scope}",
    )
    assert resp_403.status_code == 403

    # Token with documents.read -> cross-tenant doc returns 404 JSON
    cred_ok, key_ok = ApiCredential.issue(
        tenant_a, "Read Scope", scopes="documents.read", created_by=admin_user
    )
    cache.delete(f"dms_api_rl:{cred_ok.pk}")
    resp_idor = client.get(
        reverse("documents:api_v1_document_detail", args=[doc_b.pk]),
        HTTP_AUTHORIZATION=f"Bearer {key_ok}",
    )
    assert resp_idor.status_code == 404
    assert resp_idor.json() == {"error": "Document not found"}

    # Rate limit enforcement -> 429 on 2nd request when max_requests=1
    RateLimitPolicy.objects.create(
        tenant=tenant_a,
        name="Strict Test Limit",
        credential=cred_ok,
        max_requests=1,
        window="minute",
        is_active=True,
    )
    resp_429 = client.get(
        reverse("documents:api_v1_documents_list"),
        HTTP_AUTHORIZATION=f"Bearer {key_ok}",
    )
    assert resp_429.status_code == 429


@pytest.mark.django_db
def test_integration_ecosystem_encrypted_secret_never_leaks_in_list_or_repeat_detail(
    client, admin_user, tenant_a
):
    conn = DocumentExternalConnector(
        tenant=tenant_a,
        name="Secret Leak Guard Connector",
        connector_family="cloud_storage",
        provider="box",
        owner=admin_user,
    )
    raw = conn.generate_auth_secret()
    conn.save()
    assert conn.auth_secret != raw

    client.force_login(admin_user)
    list_html = client.get(reverse("documents:external_connector_list")).content.decode()
    assert raw not in list_html
    assert conn.auth_secret not in list_html

    detail_html = client.get(
        reverse("documents:external_connector_detail", args=[conn.pk])
    ).content.decode()
    assert raw not in detail_html
    assert conn.auth_secret not in detail_html
