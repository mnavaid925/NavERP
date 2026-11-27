import time

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.decorators import tenant_admin_required
from apps.core.utils import write_audit_log
from apps.documents.forms.IntegrationEcosystem.DocumentExternalConnectors import (
    DocumentExternalConnectorForm,
)
from apps.documents.models.IntegrationEcosystem.DocumentExternalConnectors import (
    DocumentExternalConnector,
)
from apps.documents.views._common import (
    documents_object,
    documents_scope,
    paginate_queryset,
)


def _store_revealed_connector_secret(request, connector_pk, raw_secret):
    request.session["_dcon_secret_reveal"] = {
        "pk": connector_pk,
        "secret": raw_secret,
        "created_ts": time.time(),
    }


@login_required
def external_connector_list(request):
    qs = documents_scope(
        DocumentExternalConnector.objects.select_related(
            "default_folder", "default_schema", "owner"
        ).defer("auth_secret", "config_json"),
        request,
    )

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(name__icontains=q)
            | Q(number__icontains=q)
            | Q(base_url__icontains=q)
            | Q(inbound_email_alias__icontains=q)
            | Q(remote_root_path__icontains=q)
        )

    connector_family = request.GET.get("connector_family", "").strip()
    if connector_family:
        qs = qs.filter(connector_family=connector_family)

    provider = request.GET.get("provider", "").strip()
    if provider:
        qs = qs.filter(provider=provider)

    status = request.GET.get("status", "").strip()
    if status:
        qs = qs.filter(status=status)

    stats = qs.aggregate(
        total_count=Count("id"),
        connected_count=Count("id", filter=Q(status="connected")),
        sandbox_count=Count("id", filter=Q(is_sandbox=True)),
        error_count=Count("id", filter=Q(status="error")),
    )

    page_obj = paginate_queryset(qs, request, per_page=15)

    context = {
        "connectors": page_obj.object_list,
        "page_obj": page_obj,
        "total_count": stats["total_count"] or 0,
        "connected_count": stats["connected_count"] or 0,
        "sandbox_count": stats["sandbox_count"] or 0,
        "error_count": stats["error_count"] or 0,
        "family_choices": DocumentExternalConnector.CONNECTOR_FAMILY_CHOICES,
        "provider_choices": DocumentExternalConnector.PROVIDER_CHOICES,
        "status_choices": DocumentExternalConnector.STATUS_CHOICES,
        "q": q,
        "connector_family": connector_family,
        "provider": provider,
        "status": status,
    }
    return render(
        request,
        "documents/integration_ecosystem/external_connector/list.html",
        context,
    )


@tenant_admin_required
def external_connector_create(request):
    if request.method == "POST":
        form = DocumentExternalConnectorForm(request.POST, tenant=request.tenant)
        if form.is_valid():
            connector = form.save(commit=False)
            connector.tenant = request.tenant
            connector.owner = request.user
            generated_secret = None
            if not connector.auth_secret:
                generated_secret = connector.generate_auth_secret()
            connector.save()
            if generated_secret:
                _store_revealed_connector_secret(request, connector.pk, generated_secret)
            write_audit_log(
                request.user,
                connector,
                "create",
                {"detail": f"Created external connector {connector.number} ({connector.name})"},
                tenant=request.tenant,
            )
            messages.success(request, f"Connector {connector.number} created.")
            return redirect("documents:external_connector_detail", pk=connector.pk)
    else:
        form = DocumentExternalConnectorForm(tenant=request.tenant)

    return render(
        request,
        "documents/integration_ecosystem/external_connector/form.html",
        {"form": form, "is_edit": False},
    )


@login_required
def external_connector_detail(request, pk):
    connector = documents_object(
        request,
        DocumentExternalConnector,
        pk,
        select_related=(
            "core_connector",
            "mapping_template",
            "default_folder",
            "default_schema",
            "on_ingest_process",
            "owner",
        ),
    )
    revealed_secret = None
    reveal = request.session.get("_dcon_secret_reveal")
    if reveal is not None:
        if reveal.get("pk") == connector.pk and (time.time() - reveal.get("created_ts", 0)) < 120:
            revealed_secret = reveal.get("secret")
        request.session.pop("_dcon_secret_reveal", None)

    recent_jobs = connector.sync_jobs.filter(tenant=request.tenant).order_by("-created_at")[:10]
    recent_links = (
        connector.record_links.filter(tenant=request.tenant)
        .select_related("document", "party")
        .order_by("-created_at")[:10]
    )

    return render(
        request,
        "documents/integration_ecosystem/external_connector/detail.html",
        {
            "connector": connector,
            "recent_jobs": recent_jobs,
            "recent_links": recent_links,
            "revealed_secret": revealed_secret,
        },
    )


@tenant_admin_required
def external_connector_edit(request, pk):
    connector = documents_object(request, DocumentExternalConnector, pk)
    if request.method == "POST":
        form = DocumentExternalConnectorForm(
            request.POST, instance=connector, tenant=request.tenant
        )
        if form.is_valid():
            connector = form.save()
            write_audit_log(
                request.user,
                connector,
                "update",
                {"detail": f"Updated external connector {connector.number} ({connector.name})"},
                tenant=request.tenant,
            )
            messages.success(request, f"Connector {connector.number} updated.")
            return redirect("documents:external_connector_detail", pk=connector.pk)
    else:
        form = DocumentExternalConnectorForm(instance=connector, tenant=request.tenant)

    return render(
        request,
        "documents/integration_ecosystem/external_connector/form.html",
        {"form": form, "connector": connector, "is_edit": True},
    )


@tenant_admin_required
@require_POST
def external_connector_delete(request, pk):
    connector = documents_object(request, DocumentExternalConnector, pk)
    label = f"{connector.number} — {connector.name}"
    write_audit_log(
        request.user,
        connector,
        "delete",
        {"detail": f"Deleted external connector {label}"},
        tenant=request.tenant,
    )
    connector.delete()
    messages.success(request, f"Connector {label} deleted.")
    return redirect("documents:external_connector_list")


@tenant_admin_required
@require_POST
def external_connector_test_connection(request, pk):
    connector = documents_object(request, DocumentExternalConnector, pk)
    connector.mark_sync_tested("simulated_ok")
    if not connector.sync_cursor_token:
        connector.sync_cursor_token = f"cur_{timezone.now().strftime('%Y%m%d%H%M%S')}"
    connector.save(
        update_fields=["last_sync_at", "last_sync_status", "status", "sync_cursor_token", "updated_at"]
    )
    write_audit_log(
        request.user,
        connector,
        "update",
        {"detail": f"Tested connection for {connector.number} (simulated_ok)"},
        tenant=request.tenant,
    )
    messages.success(
        request,
        f"Connection check passed for {connector.number} (sandbox/local simulation).",
    )
    return redirect("documents:external_connector_detail", pk=connector.pk)


@tenant_admin_required
@require_POST
def external_connector_rotate_secret(request, pk):
    connector = documents_object(request, DocumentExternalConnector, pk)
    raw = connector.generate_auth_secret()
    connector.save(update_fields=["auth_secret", "auth_secret_prefix", "updated_at"])
    _store_revealed_connector_secret(request, connector.pk, raw)
    write_audit_log(
        request.user,
        connector,
        "update",
        {"detail": f"Rotated encrypted credential for {connector.number}"},
        tenant=request.tenant,
    )
    messages.success(request, "Credential rotated. Copy the one-time secret shown below.")
    return redirect("documents:external_connector_detail", pk=connector.pk)
