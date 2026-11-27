from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.shortcuts import render

from apps.documents.models.IntegrationEcosystem.DocumentApiApps import DocumentApiApp
from apps.documents.models.IntegrationEcosystem.DocumentExternalConnectors import (
    DocumentExternalConnector,
)
from apps.documents.models.IntegrationEcosystem.DocumentSyncJobs import DocumentSyncJob
from apps.documents.models.IntegrationEcosystem.ExternalRecordLinks import (
    ExternalRecordLink,
)
from apps.documents.models.WorkflowAutomation.DocumentWebhookTriggers import (
    DocumentWebhookTrigger,
)
from apps.documents.views._common import documents_scope


@login_required
def integration_hub(request):
    connectors_qs = documents_scope(DocumentExternalConnector.objects.all(), request)
    links_qs = documents_scope(ExternalRecordLink.objects.all(), request)
    jobs_qs = documents_scope(DocumentSyncJob.objects.all(), request)
    apps_qs = documents_scope(DocumentApiApp.objects.all(), request)
    webhooks_qs = documents_scope(DocumentWebhookTrigger.objects.all(), request)

    connector_stats = connectors_qs.aggregate(
        total=Count("id"),
        connected=Count("id", filter=Q(status="connected")),
        errors=Count("id", filter=Q(status="error")),
    )
    link_stats = links_qs.aggregate(
        total=Count("id"),
        synced=Count("id", filter=Q(sync_status="synced")),
        conflicts=Count("id", filter=Q(sync_status="conflict")),
    )
    job_stats = jobs_qs.aggregate(
        total=Count("id"),
        completed=Count("id", filter=Q(status="completed")),
        items_scanned=Sum("items_scanned"),
    )
    app_stats = apps_qs.aggregate(
        total=Count("id"),
        live=Count("id", filter=Q(status="live")),
        sandbox=Count("id", filter=Q(environment="sandbox")),
    )

    context = {
        "connector_stats": connector_stats,
        "link_stats": link_stats,
        "job_stats": job_stats,
        "app_stats": app_stats,
        "webhook_count": webhooks_qs.count(),
        "recent_connectors": connectors_qs.only(
            "id", "number", "name", "provider", "status", "updated_at"
        ).order_by("-updated_at")[:6],
        "recent_links": links_qs.select_related("document", "party").order_by("-created_at")[:6],
        "recent_jobs": jobs_qs.select_related("connector").only(
            "id", "number", "job_type", "status", "created_at", "connector__id", "connector__name"
        ).order_by("-created_at")[:6],
        "recent_apps": apps_qs.order_by("-created_at")[:6],
    }
    return render(
        request,
        "documents/integration_ecosystem/integration_hub.html",
        context,
    )
